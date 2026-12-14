"""영수증 흐름: 인식/입력 → 사용자 확인·수정 → 확정 → (취소·정정).

용어 구분 (화면·API 공통)
- 인식 결과 수정: 확정 전에 영수증에서 읽은 값(상품명·수량·금액·구매처·날짜)을 고치는 것. 아직 아무것도 저장되지 않음
- 장보기 연결 해제: 확정 후 한 줄의 장보기 연결만 끊음. 그 항목의 구매 완료 수량을 되돌리고, 구매 기록은 '계획 없이 구매'로 남김
- 냉장고 등록 제외: 냉장고로 넘길 목록에서만 뺌. 구매 기록·가계부는 그대로
- 구매 기록 취소: 영수증 전체를 취소. 구매 기록(상품별)·가계부 결제 1건을 모두 취소하고 장보기 구매 완료 수량을 되돌림
- 정정: 구매 기록 취소 + 같은 내용으로 새 확인 화면(초안)을 만들어 고친 뒤 다시 확정

연결 ID: 가계부 거래(Expense)의 receipt_id / receipt_line_id, 영수증 줄의 purchase_expense_id, 영수증의 payment_expense_id.
영수증으로 만든 거래는 장보기·가계부 화면에서 하나씩 취소·금액 수정할 수 없고(서로 어긋남 방지) 영수증 단위로만 처리합니다.
"""
import base64
import binascii
import hashlib
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from modules.budget.schemas import ExpenseKind
from modules.budget.service import service as budget_service
from modules.shopping.chat import josa
from modules.shopping.schemas import ShoppingItem
from modules.shopping.service import ShoppingItemNotFound
from modules.shopping.service import service as shopping_service
from shared import llm
from shared.database import transactional
from shared.llm import LLMUnavailable

from . import keywords, matcher, name_check, product_dict, fridge_names
from .recognizer import RecognitionError, RecognitionResult, RecognizedLine, RecognizerUnavailable, get_recognizer
from .repository import InMemoryReceiptRepository, repository
from .schemas import (
    FRIDGE_CATEGORIES,
    MAX_IMAGE_BYTES,
    ConfirmResult,
    FridgeHandoffItem,
    FridgeStatus,
    LineCreate,
    LineKind,
    LineUpdate,
    LineView,
    LinkMode,
    PhotoReceiptCreate,
    ProductHistory,
    Receipt,
    ReceiptCreate,
    ReceiptLine,
    ReceiptSource,
    ReceiptStatus,
    ReceiptSummary,
    ReceiptUpdate,
    ReceiptView,
    Recommendation,
    RecognizeRequest,
    Storage,
)

logger = logging.getLogger(__name__)

UNPLANNED_MEMO = "장보기 연결 없음 · 계획 없이 구매"
FRIDGE_FIELDS = {"to_fridge", "fridge_name", "fridge_qty", "fridge_unit", "fridge_category", "fridge_storage"}
_MAGIC = {"image/jpeg": (b"\xff\xd8\xff",), "image/png": (b"\x89PNG\r\n\x1a\n",), "image/webp": (b"RIFF",)}


class ReceiptNotFound(Exception):
    pass


class ReceiptError(ValueError):
    """잘못된 입력 (422). 메시지를 사용자에게 보여줌."""


class ReceiptConflict(Exception):
    """상태상 할 수 없는 요청 (409): 이미 확정·취소됨, 같은 영수증 중복 등."""


# 이미 냉장고로 넘긴 줄 (예전 '연결 대기' 기록 포함) — 다시 넘기지 않음
SENT = (FridgeStatus.pending_module, FridgeStatus.sent)
_FRIDGE_GROUP = {"채소": "produce", "과일": "produce", "육류": "meat", "수산물": "seafood", "유제품": "dairy", "달걀": "dairy",
                 "두부류": "pantry", "양념": "pantry", "곡류": "pantry", "밀키트": "other", "음료": "other", "간식": "other", "기타": "other"}
_FRIDGE_STORAGE = {Storage.fridge: "refrigerated", Storage.freezer: "frozen", Storage.room: "room_temperature"}


def send_to_fridge(items: list[FridgeHandoffItem]) -> FridgeStatus:
    """Register stock + activity + sent status atomically, once per receipt line."""
    from modules.fridge.schemas import FridgeItemCreate
    from modules.fridge.store import store
    from shared.database import enabled

    payloads=[]
    for item in items:
        if not item.ingredient_name:
            raise ReceiptError("추천용 재료를 확인한 뒤 냉장고에 넣어 주세요.")
        payloads.append(FridgeItemCreate(
            name=item.display_name, ingredient_name=item.ingredient_name,
            amount=item.quantity, unit=item.unit, expires_on=item.expires_on,
            group=_FRIDGE_GROUP.get(item.category, "other"), storage_method=_FRIDGE_STORAGE.get(item.storage, "refrigerated")))
    if enabled():
        from .fridge_activity import register_receipt_inventory
        register_receipt_inventory(items,payloads)
    else:
        fridge=store()
        for payload in payloads:
            fridge.create(payload)
    logger.info("receipt → fridge saved (%d items)", len(items))
    return FridgeStatus.sent


def _qty_text(value: float | None, unit: str | None) -> str:
    if value is None:
        return "?"
    text = str(int(value)) if float(value).is_integer() else f"{value:g}"
    return f"{text}{unit or ''}"


class ReceiptService:
    def __init__(self, repo: InMemoryReceiptRepository) -> None:
        self.repo = repo

    # ---------- 만들기 ----------

    def _new_line(self, fields: LineCreate | dict[str, Any]) -> ReceiptLine:
        data = fields.model_dump() if isinstance(fields, LineCreate) else dict(fields)
        line = ReceiptLine(id=self.repo.new_line_id(), **data)
        updates: dict[str, Any] = {}
        if not line.size_text:
            updates["size_text"] = matcher.split_size(line.raw_name)  # 원문 끝 용량 표기만 기계적으로 분리
        learned = self.repo.get_learned(matcher.key_of(line.raw_name)) if line.raw_name else None
        if learned:  # 같은 원문으로 사용자가 전에 확정한 값만 미리 채움 (연결은 채우지 않음)
            for key in ("standard_name", "brand_product"):
                if not getattr(line, key) and learned.get(key):
                    updates[key] = learned[key]
        if line.kind is LineKind.product and not (line.standard_name or updates.get("standard_name")):
            updates.update(self._auto_name(line.raw_name))
        # 보관 방법: 전에 고른 값 → 상품 사전 (모르면 비워 둠). 확인 화면에서 바로 보이고 고칠 수 있음
        if line.kind is LineKind.product and not line.fridge_storage:
            guess = (learned or {}).get("fridge_storage") or product_dict.storage(line.raw_name, updates.get("standard_name") or line.standard_name)
            if guess:
                updates["fridge_storage"] = Storage(guess)
        return line.model_copy(update=updates) if updates else line

    def _recognized_line(self, found: RecognizedLine) -> ReceiptLine:
        # 비식재료(AI가 '먹는 것 아님'): 자동 제외 → 이름·보관·연결 없이 non_food 줄 (kind를 product로 바꾸면 되돌림)
        if found.kind == "product" and found.not_food:
            return self._new_line({"raw_name": found.raw_name, "quantity": found.quantity, "unit": found.unit,
                                   "line_amount": found.line_amount, "kind": LineKind.non_food,
                                   "link_mode": LinkMode.none})
        # 글자가 잘린 상품명: AI가 알려 준 전체 이름이 원문을 이어 쓴 것이면 brand_product에 저장 (원문 raw_name은 그대로)
        full = matcher.completed_name(found.raw_name, found.full_name) if found.kind == "product" else None
        line = self._new_line({"raw_name": found.raw_name, "quantity": found.quantity, "unit": found.unit,
                               "line_amount": found.line_amount, "kind": found.kind,
                               **({"brand_product": full} if full else {})})
        if full and line.standard_name_auto:  # 잘린 원문보다 전체 이름으로 사전·키워드를 다시 찾음
            renamed = self._auto_name(full)
            if renamed["standard_name"]:
                line = line.model_copy(update=renamed)
        # 이름: 전에 사용자가 확정한 이름 → 상품 사전(새우깡·메로나 같은 상품 이름) → LLM이 찾은 식재료 이름 → 키워드
        known = product_dict.product(line.raw_name) or (product_dict.product(full) if full else None)
        if found.ingredient and not known and (line.standard_name_auto or not line.standard_name):
            line = line.model_copy(update={"standard_name": found.ingredient, "standard_name_auto": True})
        elif found.unsure and not known and line.standard_name_auto:
            # 수상한데 AI도 확인 못 함 → 임의로 넣지 않고 빈칸 (사전 이름은 '식재료 이름 제안' 버튼에 남음, 전에 고른 이름은 그대로)
            line = line.model_copy(update={"standard_name": None, "standard_name_auto": False,
                                           "fridge_storage": Storage(w) if (w := product_dict.written_storage(line.raw_name)) else None})
            return line
        # 냉장고 보관 방법: 전에 같은 상품에 고른 값(확정 후 미리 채움) → 상품명에 적힌 냉동·냉장 / 상품 사전 → AI 추측 → 기본 재료 사전
        if line.kind is LineKind.product:
            learned = (self.repo.get_learned(matcher.key_of(line.raw_name)) if line.raw_name else None) or {}
            if learned.get("fridge_storage"):
                line = line.model_copy(update={"fridge_storage": Storage(learned["fridge_storage"])})
            else:
                sure = product_dict.written_storage(full or line.raw_name) or (known[1] if known else None)
                guess = sure or found.storage or product_dict.basic_storage(line.standard_name)
                line = line.model_copy(update={"fridge_storage": Storage(guess) if guess else None})
        return line

    def _auto_name(self, raw_name: str | None) -> dict[str, Any]:
        """원문에서 표준 품목명 채우기: 전에 확정한 이름 → 상품 사전(새우깡 등) → 품목 키워드. 못 찾으면 비워 둠."""
        learned = (self.repo.get_learned(matcher.key_of(raw_name)) if raw_name else None) or {}
        if learned.get("standard_name"):
            return {"standard_name": learned["standard_name"], "standard_name_auto": False}
        known = product_dict.product(raw_name)
        name = known[0] if known else keywords.extract(raw_name)
        return {"standard_name": name, "standard_name_auto": name is not None}

    def _auto_link(self, line: ReceiptLine, items: list[ShoppingItem]) -> tuple[LinkMode, int | None]:
        """인식한 상품·재료명으로 구매 완료 수량을 반영할 장보기 항목을 고른다."""
        ranked = []
        for item in items:
            if item.done or matcher.shopping_quantity(line.quantity, line.unit, item.unit) is None:
                continue
            score = matcher.auto_match_score(line, item)
            if score:
                ranked.append((score, int(item.cart_qty > 0), int(line.unit == item.unit), item))
        ranked.sort(key=lambda candidate: candidate[:3], reverse=True)
        if ranked:
            best = ranked[0]
            tied = [candidate for candidate in ranked if candidate[:3] == best[:3]]
            # 동일 품목이 여러 장보기 목록에 있으면 오래된 항목부터 구매 완료로 처리한다.
            if len(tied) == 1 or len({matcher.key_of(candidate[3].name) for candidate in tied}) == 1:
                return LinkMode.item, min(tied, key=lambda candidate: candidate[3].id)[3].id
        return LinkMode.none, None

    @staticmethod
    def _auto_link_qty(line: ReceiptLine, item: ShoppingItem | None) -> float | None:
        return (matcher.shopping_quantity(line.quantity, line.unit, item.unit)
                if item and line.unit != item.unit else None)

    def _auto_links(self, receipt: Receipt, items: list[ShoppingItem] | None = None) -> Receipt:
        """확정 전 미선택 줄을 최신 장보기 목록에 연결한다. 매칭 실패는 선택 없이 통과한다."""
        if receipt.status not in (ReceiptStatus.draft, ReceiptStatus.recognition_failed):
            return receipt
        if not any(l.kind is LineKind.product and l.link_mode is LinkMode.unset for l in receipt.lines):
            return receipt
        if items is None:
            items = shopping_service.list_items().items
        lines = []
        for line in receipt.lines:
            if line.kind is LineKind.product and line.link_mode is LinkMode.unset:
                mode, item_id = self._auto_link(line, items)
                if mode is LinkMode.item:
                    item = next(i for i in items if i.id == item_id)
                    line = line.model_copy(update={"link_mode": mode, "shopping_item_id": item_id,
                                                   "link_qty": self._auto_link_qty(line, item)})
            lines.append(line)
        return receipt.model_copy(update={"lines": lines}) if lines != receipt.lines else receipt

    def _refresh_auto_links(self, before: Receipt, after: Receipt) -> Receipt:
        """이름·단위를 고친 뒤 자동으로 정한 연결만 다시 계산한다.

        고치기 전 값으로 계산한 기본 연결과 지금 연결이 같으면 자동으로 정한 것으로 보고 새 값으로 다시 정한다.
        다르면 사용자가 직접 고른 연결이므로 그대로 둔다.
        """
        items = shopping_service.list_items().items
        old_lines = {l.id: l for l in before.lines}
        lines = []
        for line in after.lines:
            old = old_lines.get(line.id)
            if old and line.kind is LineKind.product and (old.link_mode is LinkMode.unset or
                    (old.link_mode, old.shopping_item_id) == self._auto_link(old, items)):
                mode, item_id = self._auto_link(line, items)
                item = next((i for i in items if i.id == item_id), None)
                new_mode = mode if mode is LinkMode.item else LinkMode.unset
                link_qty = self._auto_link_qty(line, item)
                if (new_mode, item_id, link_qty) != (line.link_mode, line.shopping_item_id, line.link_qty):
                    line = line.model_copy(update={"link_mode": new_mode, "shopping_item_id": item_id, "link_qty": link_qty})
            lines.append(line)
        return after.model_copy(update={"lines": lines})

    def _new_receipt(self, source: ReceiptSource, **fields: Any) -> Receipt:
        now = datetime.now()
        return Receipt(id=self.repo.new_id(), status=ReceiptStatus.draft, source=source, created_at=now, updated_at=now, **fields)

    @transactional
    def create(self, data: ReceiptCreate) -> Receipt:
        """직접 입력·데모 입력으로 확인 화면(초안) 만들기. 인식 결과가 아님."""
        if data.source not in (ReceiptSource.manual, ReceiptSource.demo):
            raise ReceiptError("직접 입력은 source가 manual 또는 demo여야 해요. 사진은 /recognize를 쓰세요.")
        receipt = self._new_receipt(
            data.source, store_raw=data.store_raw, purchased_on=data.purchased_on, paid_total=data.paid_total,
            lines=[self._new_line(line) for line in data.lines],
        )
        return self.repo.save(self._auto_links(receipt))

    def create_from_photo(self, data: PhotoReceiptCreate) -> Receipt:
        """메인 사진 촬영·첨부로 확인 전 영수증 만들기. 사진 파일은 메인(uploads)에만 둠.
        1) 사진이 있으면 이미지 AI가 직접 읽음 (RECEIPT_LLM_PROVIDER 순서, 1회. 예: Gemini → 실패 시 OpenAI)
        2) AI를 못 쓰면 메인이 보낸 원문·품목(규칙), 그것도 없으면 EasyOCR 규칙으로 읽음
        AI 응답을 기다리는 동안 DB 연결을 잡지 않도록 저장은 따로 함."""
        from . import vision_reader
        from .easyocr_recognizer import EasyOCRRecognizer

        image = self._photo_bytes(data.image_base64, data.content_type) if data.image_base64 else None
        found: RecognitionResult | None = None
        if image and vision_reader.enabled():
            try:
                found = vision_reader.read_receipt(image)
            except (RecognitionError, LLMUnavailable) as error:
                logger.warning("photo receipt: image AI failed (%s), using rule recognition", error)
        if found is None and image and not data.text.strip() and not data.items:
            try:
                reader = EasyOCRRecognizer()
                found = reader.parse_rows(reader.read_rows(image))
            except (RecognitionError, RecognizerUnavailable) as error:
                logger.warning("photo receipt: EasyOCR fallback failed (%s)", error)
        if found is None and data.items:  # 메인이 보낸 품목: 규칙으로 정한 이름이라 같은 안전장치를 거침
            found = self._home_items(data)
        return self._save_photo(data, self._double_check(found) if found is not None else None)

    def _home_items(self, data: PhotoReceiptCreate) -> RecognitionResult:
        """메인 사진 인식이 보낸 품목 + 원문의 구매처·날짜·결제 총액·할인 줄 (LLM 호출 없음)."""
        from .easyocr_recognizer import header_and_extras

        header, extras = header_and_extras(data.text)
        header.lines = [RecognizedLine(
            raw_name=item.name, kind="fee" if re.search(r"배송비|배달비|봉투", item.name) else "product",
            quantity=None if re.search(r"배송비|배달비|봉투", item.name) else item.amount,
            unit=None if re.search(r"배송비|배달비|봉투", item.name) else item.unit, line_amount=item.total) for item in data.items]
        header.lines += extras
        return header

    def _double_check(self, found: RecognitionResult) -> RecognitionResult:
        """AI 없이 읽은 결과(engine=easyocr)만: 수상한 이름을 모아 AI에 글자로 1번 다시 묻기.
        성공하면 engine에 '+check'. AI도 못 쓰면 수상한 이름은 빈칸으로 둠 (확정 전에 확인할 것 → 제안 버튼으로 고름)."""
        if found.engine != "easyocr":
            return found
        doubtful = [l.raw_name for l in found.lines if l.kind == "product" and name_check.doubtful(l.raw_name)]
        if not doubtful:
            return found
        try:
            answers = name_check.recheck(doubtful)
        except LLMUnavailable as error:
            logger.warning("receipt name check: AI unavailable (%s), leaving doubtful names blank", error)
            for line in found.lines:
                if line.kind == "product" and line.raw_name in doubtful:
                    line.unsure = True
            return found
        for line in found.lines:
            answer = answers.get((line.raw_name or "").strip()[:60]) if line.kind == "product" else None
            if answer:
                line.ingredient, line.storage, line.full_name = answer
                line.not_food = answer[0] is None
        found.engine = "easyocr+check"
        return found

    @staticmethod
    def _photo_bytes(image_base64: str, content_type: str | None) -> bytes:
        raw = image_base64.split(",", 1)[1] if image_base64.startswith("data:") else image_base64
        try:
            image = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise ReceiptError("이미지 데이터를 읽을 수 없어요.")
        if not image or len(image) > MAX_IMAGE_BYTES:
            raise ReceiptError("사진은 8MB 이하로 올려 주세요.")
        if content_type not in _MAGIC or not image.startswith(_MAGIC[content_type]):
            raise ReceiptError("JPG·PNG·WEBP 사진만 올릴 수 있어요.")
        return image

    @transactional
    def _save_photo(self, data: PhotoReceiptCreate, found: RecognitionResult | None) -> Receipt:
        from .easyocr_recognizer import header_and_extras

        if found is not None and found.lines:
            receipt = self._new_receipt(
                ReceiptSource.chat_main, store_raw=found.store_raw, purchased_on=found.purchased_on,
                paid_total=found.paid_total, recognizer=found.engine, lines=[self._recognized_line(l) for l in found.lines])
            return self.repo.save(self._auto_links(receipt))
        header, extras = header_and_extras(data.text)
        lines = []
        for item in data.items:
            fee = bool(re.search(r"배송비|배달비|봉투", item.name))
            lines.append(self._new_line({
                "kind": LineKind.fee if fee else LineKind.product, "raw_name": item.name,
                "quantity": None if fee else item.amount, "unit": None if fee else item.unit, "line_amount": item.total}))
        lines += [self._new_line({"kind": LineKind(e.kind), "raw_name": e.raw_name, "line_amount": e.line_amount}) for e in extras]
        receipt = self._new_receipt(
            ReceiptSource.chat_main, store_raw=header.store_raw, purchased_on=header.purchased_on, paid_total=header.paid_total,
            recognizer="easyocr", lines=lines or [self._new_line({})])
        return self.repo.save(self._auto_links(receipt))

    def recognize(self, req: RecognizeRequest) -> tuple[Receipt, bool]:
        """사진 → 인식. (영수증, 새로 만들었는지). 같은 사진은 다시 만들지 않고 기존 영수증을 돌려줌."""
        raw = req.image_base64.split(",", 1)[1] if req.image_base64.startswith("data:") else req.image_base64
        try:
            image = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise ReceiptError("이미지 데이터를 읽을 수 없어요.")
        if not image:
            raise ReceiptError("빈 이미지예요.")
        if len(image) > MAX_IMAGE_BYTES:
            raise ReceiptError("사진은 8MB 이하로 올려 주세요.")
        if not image.startswith(_MAGIC[req.content_type]):
            raise ReceiptError("JPG·PNG·WEBP 사진만 올릴 수 있어요.")
        digest = hashlib.sha256(image).hexdigest()

        with self.repo.lock:
            same = [r for r in self.repo.find_by_image(digest) if r.status is not ReceiptStatus.cancelled and not r.corrected_to]
            if same:
                return same[0], False
            receipt = self._new_receipt(req.source, image_sha256=digest, has_image=True)
            self.repo.save(receipt)
            self.repo.save_image(receipt.id, image, req.content_type)

        from . import vision_reader

        recognizer = get_recognizer()
        try:
            result = None
            if vision_reader.enabled():  # 이미지 AI가 사진을 직접 읽음. 실패하면 EasyOCR(+AI 글자 해석)
                try:
                    result = vision_reader.read_receipt(image)
                except (RecognitionError, LLMUnavailable) as error:
                    logger.warning("receipt upload: image AI failed (%s), using %s", error, recognizer.name)
            if result is None:
                result = self._double_check(recognizer.recognize(image, req.content_type))
        except (RecognizerUnavailable, RecognitionError) as error:
            receipt = receipt.model_copy(update={
                "status": ReceiptStatus.recognition_failed, "recognizer": recognizer.name, "recognition_error": str(error),
            })
            return self.repo.save(receipt), True
        receipt = receipt.model_copy(update={
            "recognizer": result.engine, "store_raw": result.store_raw, "purchased_on": result.purchased_on,
            "paid_total": result.paid_total,
            "lines": [self._recognized_line(l) for l in result.lines],
        })
        return self.repo.save(self._auto_links(receipt)), True

    # ---------- 조회 ----------

    def get(self, receipt_id: int) -> Receipt:
        receipt = self.repo.get(receipt_id)
        if receipt is None:
            raise ReceiptNotFound(receipt_id)
        return receipt

    def summaries(self) -> list[ReceiptSummary]:
        return [
            ReceiptSummary(id=r.id, status=r.status, source=r.source, store_label=None, store_raw=None,
                           purchased_on=r.purchased_on, paid_total=r.paid_total, line_count=len(r.lines), created_at=r.created_at)
            for r in self.repo.all()
        ]

    def image(self, receipt_id: int) -> tuple[bytes, str]:
        self.get(receipt_id)
        stored = self.repo.get_image(receipt_id)
        if stored is None:
            raise ReceiptNotFound(receipt_id)
        return stored

    def _signature(self, r: Receipt) -> tuple:
        return (r.store_raw, r.purchased_on, r.paid_total, tuple(sorted(l.raw_name or "" for l in r.lines)))

    def _duplicate_of(self, receipt: Receipt) -> int | None:
        for other in self.repo.all():
            if other.id == receipt.id or other.status is not ReceiptStatus.confirmed:
                continue
            if receipt.image_sha256 and other.image_sha256 == receipt.image_sha256:
                return other.id
            if receipt.status is not ReceiptStatus.confirmed and self._signature(other) == self._signature(receipt):
                return other.id
        return None

    @transactional  # DB 연결 하나로 조회 (연결을 새로 여는 시간이 가장 큼)
    def view(self, receipt_id: int) -> ReceiptView:
        receipt = self.get(receipt_id)
        items = shopping_service.list_items().items
        if receipt.status in (ReceiptStatus.draft, ReceiptStatus.recognition_failed):
            auto = self._auto_links(receipt, items)
            if auto is not receipt:
                receipt = self.repo.save(auto)
        by_id = {i.id: i for i in items}
        learned_names = self.repo.get_learned_many([matcher.key_of(l.raw_name) for l in receipt.lines if l.raw_name])
        fridge_matches = self._fridge_ingredient_choices(receipt, learned_names) if receipt.status is ReceiptStatus.confirmed else {}
        lines = []
        for line in receipt.lines:
            learned = learned_names.get(matcher.key_of(line.raw_name)) if line.raw_name else None
            is_product = line.kind is LineKind.product
            lines.append(LineView(
                line=line,
                link_candidates=matcher.link_candidates(line, items, learned) if is_product else [],
                standard_name_suggestions=matcher.standard_name_suggestions(line, items, learned) if is_product else [],
                learned=learned,
                linked_item_name=by_id[line.shopping_item_id].name if line.shopping_item_id in by_id else None,
                linked_item_unit=by_id[line.shopping_item_id].unit if line.shopping_item_id in by_id else None,
                name_doubt=self._name_doubt(receipt, line),
                fridge_ingredient_name=fridge_matches.get(line.id),
                fridge_ingredient_needs_check=(receipt.status is ReceiptStatus.confirmed and is_product
                                               and line.fridge_status not in SENT and not fridge_matches.get(line.id)),
                name_note=(f"영수증 글자가 잘려 있어 AI가 '{line.brand_product}'(으)로 바꿨어요."
                           if is_product and matcher.completed_name(line.raw_name, line.brand_product) else None),
            ))
        draft = receipt.status in (ReceiptStatus.draft, ReceiptStatus.recognition_failed)
        return ReceiptView(
            receipt=receipt, lines=lines,
            duplicate_of=self._duplicate_of(receipt),
            problems=self._problems(receipt, items) if draft else [],
            warnings=[],  # 식재료 이름은 화면에서 숨김 (2026-12-11) → 이름 의심 안내는 name_doubt 값으로만
        )

    @staticmethod
    def _name_doubt(receipt: Receipt, line: ReceiptLine) -> bool:
        """AI 확인 없이 사전이 정한 이름이 수상함 → 화면에 '확인 필요' (저장은 막지 않음).
        AI로 읽었거나 AI 재확인을 마친 영수증(engine에 '+check'·'+llm'·'-vision'), 사용자가 고친 이름은 제외."""
        return (receipt.recognizer in (None, "easyocr") and line.kind is LineKind.product and bool(line.standard_name)
                and line.standard_name_auto and name_check.doubtful(line.raw_name))

    # ---------- 인식 결과 수정 (확정 전) ----------

    def _editable(self, receipt: Receipt) -> None:
        if receipt.status in (ReceiptStatus.confirmed, ReceiptStatus.cancelled):
            raise ReceiptConflict("확정·취소된 영수증은 고칠 수 없어요. '정정'으로 새로 확인해 주세요.")

    def update_header(self, receipt_id: int, data: ReceiptUpdate) -> Receipt:
        with self.repo.lock:
            receipt = self.get(receipt_id)
            self._editable(receipt)
            changes = data.model_dump(exclude_unset=True)
            if "store_label" in changes and changes["store_label"] is not None:
                changes["store_label"] = changes["store_label"].strip() or None
            return self.repo.save(receipt.model_copy(update=changes))

    def add_line(self, receipt_id: int, data: LineCreate) -> Receipt:
        with self.repo.lock:
            receipt = self.get(receipt_id)
            self._editable(receipt)
            updated = receipt.model_copy(update={"lines": [*receipt.lines, self._new_line(data)]})
            return self.repo.save(self._auto_links(updated))

    def delete_line(self, receipt_id: int, line_id: int) -> Receipt:
        with self.repo.lock:
            receipt = self.get(receipt_id)
            self._editable(receipt)
            lines = [l for l in receipt.lines if l.id != line_id]
            if len(lines) == len(receipt.lines):
                raise ReceiptNotFound(line_id)
            return self.repo.save(receipt.model_copy(update={"lines": lines}))

    def _line_index(self, receipt: Receipt, line_id: int) -> int:
        for index, line in enumerate(receipt.lines):
            if line.id == line_id:
                return index
        raise ReceiptNotFound(line_id)

    def update_line(self, receipt_id: int, line_id: int, data: LineUpdate) -> Receipt:
        """확정 전: 모든 값. 확정 후: 냉장고 값만 (냉장고 등록은 구매와 별도 단계)."""
        with self.repo.lock:
            receipt = self.get(receipt_id)
            index = self._line_index(receipt, line_id)
            line = receipt.lines[index]
            changes = data.model_dump(exclude_unset=True)
            if receipt.status is ReceiptStatus.cancelled:
                raise ReceiptConflict("취소된 영수증이에요.")
            if receipt.status is ReceiptStatus.confirmed:
                if set(changes) - FRIDGE_FIELDS:
                    raise ReceiptConflict("확정 후에는 냉장고 항목만 바꿀 수 있어요. 구매 내용은 '정정'으로 고쳐 주세요.")
            if "fridge_category" in changes and changes["fridge_category"] not in (None, *FRIDGE_CATEGORIES):
                raise ReceiptError("냉장고 카테고리 목록에서 골라 주세요.")
            if changes.get("link_mode") is LinkMode.item or ("shopping_item_id" in changes and changes["shopping_item_id"] is not None):
                item_id = changes.get("shopping_item_id", line.shopping_item_id)
                try:
                    shopping_service.get_item(item_id or 0)
                except ShoppingItemNotFound:
                    raise ReceiptError("연결할 장보기 항목을 찾을 수 없어요.")
                changes["link_mode"] = LinkMode.item
            if changes.get("link_mode") in (LinkMode.none, LinkMode.unset):
                changes["shopping_item_id"] = None
                changes["link_qty"] = None
            if "standard_name" in changes:
                changes["standard_name_auto"] = False  # 사용자가 정한 이름은 자동으로 바꾸지 않음
            elif "raw_name" in changes and line.kind is LineKind.product and (line.standard_name_auto or not line.standard_name):
                changes.update(self._auto_name(changes["raw_name"]))
            line = line.model_copy(update=changes)
            if receipt.status is ReceiptStatus.confirmed and "to_fridge" in changes:
                if line.to_fridge:
                    problems = self._fridge_problems(line)
                    if problems:
                        raise ReceiptError(" ".join(problems))
                    line = line.model_copy(update={"fridge_status": send_to_fridge([self._handoff(receipt, line)])})
                else:
                    line = line.model_copy(update={"fridge_status": FridgeStatus.excluded})
            lines = list(receipt.lines)
            lines[index] = line
            updated = receipt.model_copy(update={"lines": lines})
            if not {"link_mode", "shopping_item_id"} & set(changes) and {"raw_name", "standard_name", "unit"} & set(changes):
                updated = self._refresh_auto_links(receipt, updated)
            return self.repo.save(updated)

    def delete(self, receipt_id: int) -> None:
        """확정 전 영수증(초안·인식 실패)만 삭제. 확정한 영수증은 '구매 기록 취소'를 써야 함."""
        with self.repo.lock:
            receipt = self.get(receipt_id)
            if receipt.status not in (ReceiptStatus.draft, ReceiptStatus.recognition_failed):
                raise ReceiptConflict("확정·취소된 영수증은 기록을 남겨요. 삭제 대신 '구매 기록 취소'나 '정정'을 써 주세요.")
            self.repo.delete(receipt_id)

    # ---------- 확정 ----------

    def _fridge_problems(self, line: ReceiptLine) -> list[str]:
        name = line.raw_name or f"{line.id}번 줄"
        missing = [label for label, value in (
            ("표시 이름", line.fridge_name), ("수량", line.fridge_qty), ("단위", line.fridge_unit),
            ("보관 방법", line.fridge_storage),  # 카테고리는 냉장고 표에 칸이 없어 묻지 않음
        ) if not value]
        return [f"'{name}' 냉장고 {josa('·'.join(missing), '을', '를')} 확인해 주세요."] if missing else []

    def _problems(self, receipt: Receipt, shopping_items: list[ShoppingItem] | None = None) -> list[str]:
        problems = [f"{josa(field, '을', '를')} 확인해 주세요." for field in receipt.needs_check]
        products = [l for l in receipt.lines if l.kind is LineKind.product]
        if not products:
            problems.append("상품을 한 개 이상 입력해 주세요.")
        items = {i.id: i for i in (shopping_service.list_items().items if shopping_items is None else shopping_items)}
        for line in products:
            name = line.raw_name or f"{line.id}번 줄"
            missing = [m for m in line.needs_check if m != "금액"]  # 상품별 금액은 없어도 됨 (가계부는 결제 총액 기준)
            if missing:
                problems.append(f"'{name}'의 {josa('·'.join(missing), '을', '를')} 확인해 주세요.")
            # 식재료 이름(standard_name)은 화면에서 숨기고 장보기 연결에만 씀 (2026-12-11) → 비어 있어도 확정을 막지 않음
            if line.link_mode is LinkMode.item:
                item = items.get(line.shopping_item_id or -1)
                if item is None:
                    problems.append(f"'{name}'에 연결한 장보기 항목이 사라졌어요. 다시 골라 주세요.")
                elif line.unit != item.unit and not line.link_qty:
                    problems.append(f"'{name}'은(는) 단위가 달라요({line.unit or '?'} ↔ {item.unit}). 장보기 '{item.name}'에 반영할 수량을 {item.unit} 단위로 입력해 주세요.")
            if line.to_fridge:
                problems.extend(self._fridge_problems(line))
        if receipt.budget_excludes_non_food and receipt.paid_total is not None and receipt.non_food_total is None:
            problems.append("비식재료 금액을 알 수 없어 가계부에서 뺄 수 없어요. 상품 금액을 입력하거나 '비식재료 포함'을 골라 주세요.")
        return problems

    def _handoff(self, receipt: Receipt, line: ReceiptLine) -> FridgeHandoffItem:
        return FridgeHandoffItem(
            receipt_id=receipt.id, receipt_line_id=line.id, raw_name=line.raw_name or "", display_name=line.fridge_name or "",
            quantity=line.fridge_qty or 0, unit=line.fridge_unit or "", category=line.fridge_category or "",
            storage=line.fridge_storage, purchased_on=receipt.purchased_on, store_label="",
            status=line.fridge_status,
        )

    def fridge_handoff(self, receipt_id: int) -> list[FridgeHandoffItem]:
        receipt = self.get(receipt_id)
        if receipt.status is not ReceiptStatus.confirmed:
            return []
        return [self._handoff(receipt, l) for l in receipt.lines if l.to_fridge and l.fridge_status in SENT]

    def _record_line(self, receipt: Receipt, line: ReceiptLine, request_key: str) -> int:
        """줄 하나를 구매 기록으로. 연결이면 장보기 구매 완료 수량 반영(장바구니 기록과 별개), 아니면 계획 없이 구매."""
        if line.link_mode is LinkMode.item:
            item = shopping_service.get_item(line.shopping_item_id or 0)
            quantity = line.link_qty or line.quantity or 0
            expense, _, _ = shopping_service.record_purchase(
                item.id, quantity, None, receipt.purchased_on, request_key,
                site_label="", site_code=None,
                receipt_id=receipt.id, receipt_line_id=line.id, raw_name=line.raw_name,
            )
            return expense.id
        expense = budget_service.record_purchase(
            shopping_item_id=None, item_name=line.standard_name or line.raw_name or "상품", site="",
            site_code=None, quantity=line.quantity or 0, unit=line.unit or "", amount=None,
            purchased_on=receipt.purchased_on, memo=UNPLANNED_MEMO,
            receipt_id=receipt.id, receipt_line_id=line.id, raw_name=line.raw_name,
        )
        return expense.id

    def _learn(self, receipt: Receipt) -> None:
        """사용자가 확정한 표준명·브랜드·연결·냉장고 값을 원문 기준으로 기억 (다음 추천에 활용, 원문은 그대로)."""
        for line in receipt.lines:
            if line.kind is not LineKind.product or not line.raw_name:
                continue
            link_name = None
            if line.link_mode is LinkMode.item and line.shopping_item_id:
                try:
                    link_name = shopping_service.get_item(line.shopping_item_id).name
                except ShoppingItemNotFound:
                    pass
            # 식재료 이름은 사용자가 고른 것만 기억. 자동(AI·사전)으로 채운 이름을 그대로 두고 확정했으면
            # 기억하지 않음 → 다음에도 AI·상품 사전이 새로 판단 (예전 AI 오답 '눈을감자=과자'가 굳지 않게)
            key = matcher.key_of(line.raw_name)
            standard_name, fridge_name = line.standard_name, line.fridge_name
            if line.standard_name_auto:
                prev = self.repo.get_learned(key) or {}
                standard_name = prev.get("standard_name")
                if fridge_name == line.standard_name:  # 냉장고 이름도 자동 이름을 그대로 쓴 경우
                    fridge_name = prev.get("fridge_name")
            # 보관 방법도 같은 원칙: 상품 사전이 정하는 값과 같으면 기억할 필요 없음(사전이 다시 채움).
            # 다르면 사용자가 고른 값(사전이 AI보다 먼저라 자동으로는 달라질 수 없음)이거나 사전에 없는 상품 → 기억
            storage = line.fridge_storage.value if line.fridge_storage else None
            if storage and storage == product_dict.storage(line.raw_name, standard_name or line.standard_name):
                storage = None
            self.repo.save_learned(key, {
                "fridge_ingredient_name": (self.repo.get_learned(key) or {}).get("fridge_ingredient_name"),
                "raw_name": line.raw_name, "standard_name": standard_name, "brand_product": line.brand_product,
                "size_text": line.size_text, "unit": line.unit, "link_name": link_name,
                "fridge_category": line.fridge_category, "fridge_storage": storage,
                "fridge_name": fridge_name, "confirmed_at": datetime.now().isoformat(timespec="seconds"),
            })

    def confirm(self, receipt_id: int, request_id: str, allow_same_contents: bool = False) -> ConfirmResult:
        # Purchase confirmation and fridge handoff are distinct product stages.
        # Finish the purchase transaction before using the home inventory view:
        # its trigger locks the fridge row also referenced by purchase FKs.
        result=self._confirm_purchases(receipt_id,request_id,allow_same_contents)
        chosen=[line.id for line in result.receipt.lines if line.to_fridge and line.fridge_status not in SENT]
        if chosen:
            receipt=self.send_fridge(receipt_id,chosen)
            return self._confirm_result(receipt,created=result.created,
                message=result.message+' 냉장고 등록을 완료했어요.')
        return result

    @transactional
    def _confirm_purchases(self, receipt_id: int, request_id: str, allow_same_contents: bool = False) -> ConfirmResult:
        key = f"confirm:{receipt_id}:{request_id}"
        with self.repo.lock:
            receipt = self.get(receipt_id)
            if receipt.status is ReceiptStatus.confirmed:  # 같은 영수증 두 번 확정 → 새로 만들지 않음
                return self._confirm_result(receipt, created=False, message="이미 확정한 영수증이에요. 다시 기록하지 않았어요.")
            if receipt.status is ReceiptStatus.cancelled:
                raise ReceiptConflict("취소된 영수증이에요. '정정'으로 새로 확인해 주세요.")
            problems = self._problems(receipt)
            if problems:
                raise ReceiptError(" ".join(problems))
            auto_fridge = [line for line in receipt.lines if line.to_fridge]
            auto_names = self._fridge_ingredient_choices(receipt) if auto_fridge else {}
            if any(not auto_names.get(line.id) for line in auto_fridge):
                raise ReceiptError("추천용 재료를 확인한 뒤 냉장고에 넣어 주세요. 먼저 냉장고 선택을 해제하고 구매 기록을 확정할 수 있어요.")
            duplicate = self._duplicate_of(receipt)
            if duplicate and (receipt.image_sha256 or not allow_same_contents):
                raise ReceiptConflict(f"같은 영수증(#{duplicate})을 이미 확정했어요. 중복으로 기록하지 않았어요.")

            created_lines: list[int] = []
            payment = None
            lines = list(receipt.lines)
            try:
                before = self.repo.get(receipt.corrected_from) if receipt.corrected_from else None  # 정정해도 낸 사람 유지
                payer = budget_service.get_expense(before.payment_expense_id).paid_by if before and before.payment_expense_id else None
                payment = budget_service.record_receipt_payment(
                    receipt_id=receipt.id, store_label="", site_code=None,
                    amount=receipt.budget_amount or 0, paid_on=receipt.purchased_on, paid_by=payer,
                )
                for index, line in enumerate(lines):
                    if line.kind is not LineKind.product:
                        continue
                    expense_id = self._record_line(receipt, line, f"receipt-{receipt.id}-line-{line.id}-{request_id}")
                    created_lines.append(expense_id)
                    update: dict[str, Any] = {"purchase_expense_id": expense_id}
                    lines[index] = line.model_copy(update=update)
            except Exception:
                # 중간 실패: 만든 기록을 모두 되돌려 장보기 수량·가계부가 어긋나지 않게 함
                for expense_id in created_lines:
                    self._cancel_purchase(expense_id)
                if payment is not None:
                    budget_service.cancel_expense(payment.id, from_receipt=True)
                raise

            lines = [self._prefill_fridge(l) for l in lines]
            receipt = receipt.model_copy(update={"lines": lines, "payment_expense_id": payment.id,
                                                 "status": ReceiptStatus.confirmed, "confirmed_at": datetime.now()})
            receipt = self.repo.save(receipt)
            self.repo.save_request(key, receipt.id)
            self._learn(receipt)
            linked = sum(1 for l in receipt.lines if l.link_mode is LinkMode.item)
            unplanned = sum(1 for l in receipt.lines if l.kind is LineKind.product and l.link_mode is LinkMode.none)
            message = (f"확정했어요. 구매 기록 {len(created_lines)}건(장보기 연결 {linked} · 계획 없이 구매 {unplanned}), "
                       f"가계부 지출 1건 {receipt.budget_amount or 0:,}원"
                       + (" (비식재료 금액 제외)." if receipt.budget_excludes_non_food and receipt.non_food_total else "."))
            return self._confirm_result(receipt, created=True, message=message)

    # ---------- 냉장고에 넣을까요? (확정 후 단계) ----------

    def _fridge_ingredient_choices(self, receipt: Receipt, learned_names=None) -> dict[int, str]:
        """Use exact dictionary/alias matches; uncertain extraction needs confirmation."""
        if learned_names is None:
            learned_names = self.repo.get_learned_many([matcher.key_of(l.raw_name) for l in receipt.lines if l.raw_name])
        candidates = {}
        for line in receipt.lines:
            if line.kind is not LineKind.product:
                continue
            learned = learned_names.get(matcher.key_of(line.raw_name)) if line.raw_name else None
            confirmed = (learned or {}).get('fridge_ingredient_name')
            candidates[line.id] = [confirmed, line.raw_name]
            if not self._name_doubt(receipt, line):
                candidates[line.id].append(line.standard_name)
        canonical = fridge_names.canonical_names([n for values in candidates.values() for n in values if n])
        result = {}
        for line_id, values in candidates.items():
            # A user's previous explicit selection has priority, but is revalidated.
            if values[0] and values[0].strip() in canonical:
                result[line_id] = canonical[values[0].strip()]
                continue
            matches = {canonical[n.strip()] for n in values[1:] if n and n.strip() in canonical}
            if len(matches) == 1:
                result[line_id] = matches.pop()
        return result

    def _prefill_fridge(self, line: ReceiptLine) -> ReceiptLine:
        """확정 직후 '냉장고에 표시할 이름' 카드에 보여줄 값을 미리 채움 (넘기지는 않음, 사용자가 [수정]으로 고침).
        이름: 직접 고친 값 → 전에 확정한 값 → 표준 품목명 → 연결한 장보기 이름 → 원문.
        수량: 장보기에 연결했으면 장보기 단위 (예: 두부 2모), 아니면 영수증 수량·단위.
        카테고리: 전에 같은 상품에 고른 값만 (처음 보는 상품은 비워 두고 사용자가 고름)."""
        if line.kind is not LineKind.product:
            return line
        learned = (self.repo.get_learned(matcher.key_of(line.raw_name)) if line.raw_name else None) or {}
        item = None
        if line.link_mode is LinkMode.item and line.shopping_item_id:
            try:
                item = shopping_service.get_item(line.shopping_item_id)
            except ShoppingItemNotFound:
                item = None
        # 이름: 인식한 상품명 그대로 (잘렸으면 AI 전체 이름, 원문 끝 용량은 뺌). 식재료 이름은 연결용이라 쓰지 않음
        shown = line.raw_name
        if shown and line.size_text and shown.endswith(line.size_text):
            shown = shown[: -len(line.size_text)].strip()
        name = line.fridge_name or learned.get("fridge_name") or line.brand_product or shown or line.standard_name
        if item is not None:
            qty, unit = (line.link_qty or line.quantity), item.unit
        else:
            qty, unit = line.quantity, line.unit
        storage = (line.fridge_storage or learned.get("fridge_storage")
                   or product_dict.storage(line.raw_name, line.standard_name) or "냉장")
        category = line.fridge_category or learned.get("fridge_category")
        return line.model_copy(update={
            "fridge_name": (name or "")[:30] or None,
            "fridge_qty": line.fridge_qty or qty,
            "fridge_unit": line.fridge_unit or unit,
            "fridge_category": category if category in FRIDGE_CATEGORIES else None,
            "fridge_storage": Storage(storage),
        })

    def send_fridge(self, receipt_id: int, line_ids: list[int], expiry: dict[int, date] | None = None,
                    ingredient_names: dict[int, str] | None = None) -> Receipt:
        """'선택한 N개 냉장고에 넣기': 체크한 상품만 냉장고로 넘기고, 체크를 끈 상품은 냉장고 등록 제외.
        구매 기록·가계부는 건드리지 않음. 이미 넘긴 상품은 다시 넘기지 않음(두 번 눌러도 한 번)."""
        with self.repo.lock:
            receipt = self.get(receipt_id)
            if receipt.status is not ReceiptStatus.confirmed:
                raise ReceiptConflict("구매 기록을 확정한 뒤에 냉장고에 넣을 수 있어요.")
            products = {l.id: l for l in receipt.lines if l.kind is LineKind.product}
            unknown = [i for i in line_ids if i not in products]
            if unknown:
                raise ReceiptError("이 영수증에 없는 상품이 있어요. 화면을 새로 고쳐 주세요.")
            chosen = set(line_ids)
            problems = []
            for line in products.values():
                if line.id in chosen and line.fridge_status not in SENT:
                    problems.extend(self._fridge_problems(line))
            if problems:
                raise ReceiptError(" ".join(problems))
            to_send = [l for l in products.values() if l.id in chosen and l.fridge_status not in SENT]
            resolved = self._fridge_ingredient_choices(receipt) if to_send else {}
            confirmed_names = ingredient_names or {}
            canonical = fridge_names.canonical_names(list(confirmed_names.values()))
            for line in to_send:
                if line.id in confirmed_names:
                    resolved[line.id] = canonical.get(confirmed_names[line.id].strip())
                if not resolved.get(line.id):
                    raise ReceiptError(f"'{line.fridge_name or line.raw_name}'의 추천용 재료를 확인해 주세요. 표준 재료명이나 등록된 동의어를 입력해 주세요.")
            expiry = expiry or {}
            status = send_to_fridge([self._handoff(receipt, l).model_copy(update={"expires_on": expiry.get(l.id),
                                                                                  "ingredient_name": resolved[l.id]})
                                     for l in to_send]) if to_send else None
            sent_ids = {l.id for l in to_send}
            lines = []
            for line in receipt.lines:
                if line.id in sent_ids:
                    line = line.model_copy(update={"to_fridge": True, "fridge_status": status})
                elif line.id in products and line.id not in chosen and line.fridge_status is FridgeStatus.not_selected:
                    line = line.model_copy(update={"to_fridge": False, "fridge_status": FridgeStatus.excluded})
                lines.append(line)
            receipt = self.repo.save(receipt.model_copy(update={"lines": lines, "fridge_decision": "sent"}))
            self._learn(receipt)  # 사용자가 고른 냉장고 이름·카테고리를 다음 영수증에 미리 채움
            for line in to_send:
                if line.raw_name and line.id in confirmed_names:
                    key = matcher.key_of(line.raw_name)
                    learned = dict(self.repo.get_learned(key) or {})
                    learned['fridge_ingredient_name'] = resolved[line.id]
                    self.repo.save_learned(key, learned)
            return receipt

    def fridge_later(self, receipt_id: int) -> Receipt:
        """'나중에 결정하기': 아무것도 넘기지 않음. 영수증 화면에서 다시 열 수 있음."""
        with self.repo.lock:
            receipt = self.get(receipt_id)
            if receipt.status is not ReceiptStatus.confirmed:
                raise ReceiptConflict("구매 기록을 확정한 뒤에 고를 수 있어요.")
            if receipt.fridge_decision == "sent":
                return receipt
            return self.repo.save(receipt.model_copy(update={"fridge_decision": "later"}))

    def _confirm_result(self, receipt: Receipt, created: bool, message: str) -> ConfirmResult:
        return ConfirmResult(
            created=created, receipt=receipt, payment_expense_id=receipt.payment_expense_id or 0,
            purchase_expense_ids=[l.purchase_expense_id for l in receipt.lines if l.purchase_expense_id],
            fridge_handoff=self.fridge_handoff(receipt.id) if receipt.status is ReceiptStatus.confirmed else [],
            message=message,
        )

    # ---------- 확정 후 ----------

    def _cancel_purchase(self, expense_id: int) -> None:
        expense = budget_service.get_expense(expense_id)
        if expense.kind is ExpenseKind.shopping:
            shopping_service.cancel_purchase(expense_id, from_receipt=True)  # 연결 항목이면 구매 완료 수량 되돌림
        else:
            budget_service.cancel_expense(expense_id, from_receipt=True)

    @transactional
    def unlink(self, receipt_id: int, line_id: int) -> Receipt:
        """장보기 연결 해제: 그 항목의 구매 완료 수량만 되돌리고, 구매 기록은 '계획 없이 구매'로 다시 남김. 가계부 결제액 그대로."""
        with self.repo.lock:
            receipt = self.get(receipt_id)
            if receipt.status is not ReceiptStatus.confirmed:
                raise ReceiptConflict("확정한 영수증에서만 연결을 해제할 수 있어요. 확정 전에는 '연결 없음'을 고르면 돼요.")
            index = self._line_index(receipt, line_id)
            line = receipt.lines[index]
            if line.link_mode is not LinkMode.item:
                return receipt  # 이미 연결 없음 → 변화 없음
            if line.purchase_expense_id:
                self._cancel_purchase(line.purchase_expense_id)
            line = line.model_copy(update={"link_mode": LinkMode.none, "shopping_item_id": None, "link_qty": None})
            expense_id = self._record_line(receipt, line, f"receipt-{receipt.id}-line-{line.id}-unlinked")
            lines = list(receipt.lines)
            lines[index] = line.model_copy(update={"purchase_expense_id": expense_id})
            return self.repo.save(receipt.model_copy(update={"lines": lines}))

    @transactional
    def cancel(self, receipt_id: int) -> tuple[Receipt, bool]:
        """구매 기록 취소 (영수증 전체). 두 번 요청해도 한 번만 처리."""
        with self.repo.lock:
            receipt = self.get(receipt_id)
            if receipt.status is ReceiptStatus.cancelled:
                return receipt, False
            if receipt.status is not ReceiptStatus.confirmed:
                raise ReceiptConflict("확정 전 영수증은 취소할 기록이 없어요. 필요 없으면 삭제해 주세요.")
            for line in receipt.lines:
                if line.purchase_expense_id:
                    self._cancel_purchase(line.purchase_expense_id)
            if receipt.payment_expense_id:
                budget_service.cancel_expense(receipt.payment_expense_id, from_receipt=True)
            lines = [l.model_copy(update={"fridge_status": FridgeStatus.cancelled})
                     if l.fridge_status is FridgeStatus.pending_module else l for l in receipt.lines]
            receipt = receipt.model_copy(update={"status": ReceiptStatus.cancelled, "cancelled_at": datetime.now(), "lines": lines})
            return self.repo.save(receipt), True

    @transactional
    def correct(self, receipt_id: int) -> Receipt:
        """정정: 확정한 영수증을 취소하고 같은 내용의 새 확인 화면(초안)을 만듦. 두 번 눌러도 초안은 하나."""
        with self.repo.lock:
            receipt = self.get(receipt_id)
            if receipt.corrected_to:
                return self.get(receipt.corrected_to)
            if receipt.status is ReceiptStatus.confirmed:
                receipt, _ = self.cancel(receipt_id)
            elif receipt.status is not ReceiptStatus.cancelled:
                raise ReceiptConflict("확정 전 영수증은 그대로 고치면 돼요.")
            lines = []
            for line in receipt.lines:
                data = line.model_dump(exclude={"id", "purchase_expense_id", "fridge_status", "needs_check", "to_fridge"})
                lines.append(ReceiptLine(id=self.repo.new_line_id(), **data))
            draft = self._new_receipt(
                receipt.source, store_raw=receipt.store_raw, purchased_on=receipt.purchased_on, paid_total=receipt.paid_total,
                store_site_code=receipt.store_site_code, store_label=receipt.store_label, image_sha256=receipt.image_sha256,
                has_image=receipt.has_image, recognizer=receipt.recognizer, lines=lines, corrected_from=receipt.id,
                budget_excludes_non_food=receipt.budget_excludes_non_food,
            )
            image = self.repo.get_image(receipt.id)
            draft = self.repo.save(draft)
            if image:
                self.repo.save_image(draft.id, *image)
            self.repo.save(receipt.model_copy(update={"corrected_to": draft.id}))
            return draft

    # ---------- 추천 ----------

    def product_history(self) -> list[ProductHistory]:
        """영수증으로 확정된 구매(취소 제외)를 표준 품목명 → 브랜드·상품으로 묶음."""
        groups: dict[str, dict[str, Any]] = {}
        for receipt in self.repo.all():
            if receipt.status is not ReceiptStatus.confirmed or receipt.purchased_on is None:
                continue
            for line in receipt.lines:
                if line.kind is not LineKind.product or not line.standard_name:
                    continue
                g = groups.setdefault(line.standard_name, {"times": 0, "raw": [], "last": None})
                g["times"] += 1
                if line.raw_name and line.raw_name not in g["raw"]:
                    g["raw"].append(line.raw_name)
                if g["last"] is None or receipt.purchased_on >= g["last"][0]:
                    g["last"] = (receipt.purchased_on, line, None)
        out = []
        for name, g in groups.items():
            when, line, store = g["last"]
            out.append(ProductHistory(standard_name=name, brand_product=line.brand_product, raw_names=g["raw"],
                                      size_text=line.size_text, unit=line.unit, times=g["times"],
                                      last_purchased_on=when, last_store_label=store))
        return sorted(out, key=lambda p: p.last_purchased_on, reverse=True)

    def recommendations(self, days: int = 90, limit: int = 8) -> list[Recommendation]:
        """규칙 기반 재구매 제안 (모델 없음). 지금 살 것에 있는 품목은 제외. 목록 추가는 사용자가 확인해야 함."""
        pending = {matcher.key_of(i.name) for i in shopping_service.list_items().items if not i.done}
        out: list[Recommendation] = []
        seen: set[str] = set()
        for p in self.product_history():  # 영수증으로 확인한 구체 상품
            key = matcher.key_of(p.standard_name)
            if key in pending or key in seen:
                continue
            seen.add(key)
            product = p.brand_product  # 사용자가 확인한 브랜드·상품명이 있을 때만 상품 단위 제안
            message = (f"지난번에 산 '{product}'{'을' if product and josa(product, '을', '를').endswith('을') else '를'} 다시 담을까요?"
                       if product else f"{josa(p.standard_name, '을', '를')} 다시 살까요?")
            out.append(Recommendation(kind="product" if product else "item", standard_name=p.standard_name, product_name=product,
                                      unit=p.unit, last_purchased_on=p.last_purchased_on, times=p.times,
                                      site_label=None, message=message))
        today = date.today()
        records = budget_service.list_purchases(today - timedelta(days=days), today)
        by_name: dict[str, list] = {}
        for record in records:  # 영수증 없이 기록한 구매도 품목 종류 기준으로
            by_name.setdefault(record.item_name, []).append(record)
        for name, recs in by_name.items():
            key = matcher.key_of(name)
            if key in pending or key in seen:
                continue
            seen.add(key)
            last = max(recs, key=lambda r: r.spent_on)
            out.append(Recommendation(kind="item", standard_name=name, unit=last.unit, last_purchased_on=last.spent_on,
                                      times=len(recs), site_label=None, message=f"{josa(name, '을', '를')} 다시 살까요?"))
        out.sort(key=lambda r: (r.kind != "product", -r.times, -r.last_purchased_on.toordinal()))
        return out[:limit]


service = ReceiptService(repository)
