"""장보기 상태 변경 로직: 항목, 수량 계산, 구매 기록, 이전 데이터 변환, 룰 베이스 자동 추가.

문장 해석은 parser.py, 대화 흐름은 chat.py가 맡고 실제 변경은 모두 이 파일의 함수로만 합니다.
"""
import logging
import re
from collections import Counter
from datetime import date

from modules.budget.service import ExpenseNotFound
from modules.budget.service import service as budget_service
from modules.budget.schemas import Expense, ExpenseKind
from modules.receipt.keywords import extract as extract_ingredient
from shared.database import transactional

from .parser import normalize_text, split_name_quantity
from .repository import InMemoryShoppingRepository, repository
from .schemas import (
    AutoAddResult,
    AutoAddSkip,
    AutoRules,
    FridgeItemSnapshot,
    ItemSource,
    ItemStatus,
    LegacyItem,
    LegacyImportResult,
    ShoppingItem,
    ShoppingItemCreate,
    ShoppingItemList,
    ShoppingItemUpdate,
    PurchaseHistory,
    Recommendation,
    RecommendationList,
)
from .sites import UNASSIGNED, sites

logger = logging.getLogger(__name__)


def fridge_stock():
    """로그인한 냉장고의 지금 재고 (냉장고 모듈 저장소). 못 읽으면 None → 구매 기록만으로 추천"""
    try:
        from modules.fridge.store import store
        return store().all()
    except Exception:  # 냉장고 DB 오류·로그인 범위 밖이면 추천은 계속
        logger.warning("냉장고 재고를 읽지 못해 구매 기록만으로 추천합니다", exc_info=True)
        return None

DEFAULT_UNIT = "개"

# ---- 자동 추가 규칙 (개발자 기본값, 회의록 ①) ----
REPEAT_THRESHOLD = 3  # 3회 이상 반복 구매한 재료
ESSENTIAL_ITEMS = ("달걀", "우유")  # 필수 품목 (계란은 달걀로 봄)


class ShoppingItemNotFound(Exception):
    pass


class ShoppingError(ValueError):
    """규칙상 허용되지 않는 요청 (메시지를 사용자에게 보여줌)."""


def normalize_name(name: str) -> str:
    """같은 품목 비교용 키: 공백 정리, 대소문자 무시."""
    return normalize_text(name).casefold()


def find_ingredient(name: str, source: ItemSource) -> str | None:
    """정리된 재료명. 레시피·냉장고에서 온 이름은 이미 정리된 이름이라 사전에 없으면 그대로 씀. 직접 적은 이름은 모르면 비워 둠"""
    return extract_ingredient(name) or (normalize_text(name) if source in (ItemSource.recipe, ItemSource.auto) else None)


def ingredient_key(name: str) -> str:
    """같은 재료 비교용 키: 계란과 달걀을 같은 재료로 봄."""
    return normalize_name(extract_ingredient(name) or name)


def fmt_qty(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def record_activity(action: str, item: ShoppingItem) -> None:
    """활동 기록 연동 자리 (S-45). activity 모듈(유진) API가 정해지면 여기서 호출합니다."""
    logger.info("shopping activity: %s %s", action, item.name)


class ShoppingService:
    def __init__(self, repo: InMemoryShoppingRepository) -> None:
        self.repo = repo

    # ---- 조회 ----

    def list_items(self, status: ItemStatus = ItemStatus.all, site: str | None = None) -> ShoppingItemList:
        """순서: 살 것 → 보류 → 완료. 일부만 산 항목은 남은 수량이 있으므로 '살 것'에 남습니다."""
        items = sorted(self.repo.list_items(), key=lambda i: i.id)
        if site is not None:
            items = [i for i in items if i.site == site]
        pending = [i for i in items if not i.done and not i.on_hold]
        hold = [i for i in items if not i.done and i.on_hold]
        done = [i for i in items if i.done]
        shown = {ItemStatus.pending: pending, ItemStatus.hold: hold, ItemStatus.done: done}.get(
            status, pending + hold + done
        )
        return ShoppingItemList(items=shown, total=len(items), pending=len(pending), hold=len(hold), done=len(done))

    def get_item(self, item_id: int) -> ShoppingItem:
        item = self.repo.get(item_id)
        if item is None:
            raise ShoppingItemNotFound(item_id)
        return item

    def find_by_name(self, name: str, site: str | None = None, pending_only: bool = False) -> list[ShoppingItem]:
        key = normalize_name(name)
        found = [
            i
            for i in sorted(self.repo.list_items(), key=lambda i: i.id)
            if normalize_name(i.name) == key and (site is None or i.site == site)
        ]
        return [i for i in found if not i.done] if pending_only else found

    # ---- 항목 추가 / 수정 / 삭제 ----

    def add_item(self, data: ShoppingItemCreate) -> tuple[ShoppingItem, bool]:
        """항목 추가.

        중복 방지: 같은 사이트에 같은 이름의 미완료 항목이 있으면 기존 항목을 돌려줍니다.
        사이트가 '미지정'이면(레시피 담기 등) 사이트와 상관없이 같은 이름의 미완료 항목을 찾습니다 (S-17 규칙).
        """
        name, qty, unit = data.name, data.planned_qty, data.unit
        if qty is None:
            name, qty, parsed_unit = split_name_quantity(data.name)
            unit = unit or parsed_unit
        name = normalize_text(name)
        if not name:
            raise ShoppingError("품목 이름을 입력해 주세요.")
        if qty is None or qty <= 0:
            raise ShoppingError("계획 수량을 숫자로 입력해 주세요.")
        self._check_site(data.site)

        with self.repo.lock:
            same = self.find_by_name(name, None if data.site == UNASSIGNED else data.site, pending_only=True)
            if same:
                return same[0], False
            item = self.repo.add(
                name=name,
                site=data.site,
                planned_qty=round(qty, 2),
                unit=normalize_text(unit) if unit else DEFAULT_UNIT,
                url=data.url,
                memo=normalize_text(data.memo) if data.memo and data.memo.strip() else None,
                source=data.source,
                ingredient_name=normalize_text(data.ingredient_name or "") or find_ingredient(name, data.source),
            )
        record_activity("add", item)
        return item, True

    def update_item(self, item_id: int, data: ShoppingItemUpdate) -> ShoppingItem:
        with self.repo.lock:
            item = self.get_item(item_id)
            changes = data.model_dump(exclude_unset=True)
            for key in ("name", "site", "planned_qty", "unit", "cart_qty", "on_hold"):
                if key in changes and changes[key] is None:
                    del changes[key]  # 필수 값은 null로 지울 수 없음
            if "site" in changes:
                self._check_site(changes["site"])
            if "name" in changes:
                changes["name"] = normalize_text(changes["name"])
                if changes["name"] != item.name:
                    changes["ingredient_name"] = find_ingredient(changes["name"], ItemSource.manual)
            if "unit" in changes:
                changes["unit"] = normalize_text(changes["unit"])
            if "memo" in changes and changes["memo"] is not None:
                changes["memo"] = normalize_text(changes["memo"]) or None
            return self.repo.save(item.model_copy(update=changes))

    def set_cart(self, item_id: int, quantity: float) -> ShoppingItem:
        """장바구니 확인 수량을 '그 값으로' 기록합니다 (더하기 아님 → 같은 요청 반복해도 같은 결과)."""
        return self.update_item(item_id, ShoppingItemUpdate(cart_qty=quantity))

    def add_to_cart(self, item_id: int, quantity: float, request_id: str | None = None) -> tuple[ShoppingItem, float]:
        """'1모 더 담았어': 장바구니 확인 수량에 더합니다. (항목, 더하기 전 수량)

        더하기는 반복하면 결과가 달라지므로 request_id가 있으면 같은 요청을 한 번만 처리합니다.
        """
        if quantity <= 0:
            raise ShoppingError("더 담은 수량은 0보다 커야 해요.")
        key = f"cart:{request_id}" if request_id else None
        with self.repo.lock:
            if key and (done := self.repo.get_request(key)) is not None:
                return self.get_item(item_id), done
            item = self.get_item(item_id)
            before = item.cart_qty
            item = self.repo.save(item.model_copy(update={"cart_qty": round(before + quantity, 2)}))
            if key:
                self.repo.save_request(key, before)
            return item, before

    def set_hold(self, item_id: int, on_hold: bool) -> ShoppingItem:
        """보류/다시 살 것에 넣기. 삭제나 구매 완료가 아니며 수량은 그대로입니다."""
        return self.update_item(item_id, ShoppingItemUpdate(on_hold=on_hold))

    def delete_item(self, item_id: int) -> None:
        """항목만 지웁니다. 이미 기록한 구매 거래(가계부)는 남깁니다."""
        if not self.repo.delete(item_id):
            raise ShoppingItemNotFound(item_id)

    def clear_done(self) -> int:
        with self.repo.lock:
            done = [i.id for i in self.repo.list_items() if i.done]
            for item_id in done:
                self.repo.delete(item_id)
            return len(done)

    # ---- 구매 기록 ----

    @transactional
    def record_purchase(
        self,
        item_id: int,
        quantity: float,
        amount: int | None,
        purchased_on: date | None,
        request_id: str,
        *,
        site_label: str | None = None,
        site_code: str | None = None,
        receipt_id: int | None = None,
        receipt_line_id: int | None = None,
        raw_name: str | None = None,
        memo: str | None = None,
    ) -> tuple[Expense, ShoppingItem | None, bool]:
        """구매 완료 기록. (거래, 항목, 새로 기록했는지)

        - 같은 request_id는 한 번만 처리합니다 (두 번 눌러도 수량·지출 중복 증가 없음).
        - 구매한 만큼 장바구니 확인 수량을 줄입니다 (장바구니에서 산 것으로 봄). 반대로 장바구니 수량을 구매로 자동 전환하지는 않습니다.
        - amount가 없으면 가계부에 '금액 미입력' 거래로 남고 지출 합계에는 넣지 않습니다.
        """
        if quantity <= 0:
            raise ShoppingError("구매 수량은 0보다 커야 해요.")
        key = f"purchase:{request_id}"
        with self.repo.lock:
            done = self.repo.get_request(key)
            if done is not None:
                expense = budget_service.get_expense(done)
                return expense, self.repo.get(expense.shopping_item_id or 0), False

            item = self.get_item(item_id)
            expense = budget_service.record_purchase(
                shopping_item_id=item.id,
                item_name=item.name,
                # 영수증 확정이면 영수증의 구매처를 씀 (장보기 항목의 마트와 다를 수 있음)
                site="",  # 구매처(마트) 칸은 쓰지 않음 (2026-12-11)
                site_code=None,
                quantity=quantity,
                unit=item.unit,
                amount=amount,
                purchased_on=purchased_on,
                receipt_id=receipt_id,
                receipt_line_id=receipt_line_id,
                raw_name=raw_name,
                memo=memo,
            )
            item = self.repo.save(
                item.model_copy(
                    update={
                        "purchased_qty": round(item.purchased_qty + quantity, 2),
                        "cart_qty": round(max(item.cart_qty - quantity, 0), 2),
                    }
                )
            )
            self.repo.save_request(key, expense.id)
        record_activity("purchase", item)
        return expense, item, True

    @transactional
    def cancel_purchase(self, expense_id: int, from_receipt: bool = False) -> tuple[Expense, bool]:
        """구매 기록 취소: 가계부 거래를 취소하고 항목의 구매 완료 수량을 되돌립니다. 이미 취소됐으면 변화 없음.

        영수증으로 기록한 구매는 영수증 화면(receipt 모듈)에서만 취소·정정합니다(from_receipt=True).
        """
        with self.repo.lock:
            expense = budget_service.get_expense(expense_id)
            if expense.kind is not ExpenseKind.shopping:
                raise ShoppingError("장보기 구매 기록이 아니에요.")
            if expense.receipt_id is not None and not from_receipt:
                raise ShoppingError("영수증으로 기록한 구매는 영수증 확인 화면에서 정정·취소해 주세요.")
            expense, changed = budget_service.cancel_expense(expense_id, from_receipt=from_receipt)
            if changed and expense.shopping_item_id is not None:
                item = self.repo.get(expense.shopping_item_id)
                if item is not None:
                    self.repo.save(
                        item.model_copy(
                            update={"purchased_qty": round(max(item.purchased_qty - (expense.quantity or 0), 0), 2)}
                        )
                    )
            return expense, changed

    def purchase_history(self, month: str, site: str | None = None) -> PurchaseHistory:
        """구매 기록 탭: 해당 월에 에이밀에 기록한 구매(취소 제외). 이전 데이터의 '완료' 항목은 날짜를 몰라 따로 돌려줍니다."""
        year, mon = (int(x) for x in month.split("-"))
        start = date(year, mon, 1)
        end = date(year + (mon == 12), mon % 12 + 1, 1)
        records = budget_service.list_purchases(start, date.fromordinal(end.toordinal() - 1), site)
        from modules.receipt.display import expenses_with_receipt_stores
        records = expenses_with_receipt_stores(records)
        legacy_done = [
            i
            for i in sorted(self.repo.list_items(), key=lambda i: i.id)
            if i.done and i.source is ItemSource.legacy and (site is None or i.site == site)
        ]
        return PurchaseHistory(
            month=month,
            site=site,
            items=records,
            count=len(records),
            recorded_total=sum(e.amount for e in records if e.amount is not None),
            unpriced_count=sum(1 for e in records if e.amount_status == "missing"),  # 영수증 결제에 포함된 기록 제외
            legacy_done=legacy_done,
        )

    # ---- 마트 코드 확인 (화면에서 마트 선택은 없앰. 예전 데이터·다른 모듈 호환용) ----

    def _check_site(self, code: str) -> None:
        if not sites.exists(code):
            raise ShoppingError("없는 마트예요. 마트 목록을 새로고침해 주세요.")

    # ---- 이전 데이터 변환 ----

    def import_legacy(self, import_id: str, items: list[LegacyItem]) -> LegacyImportResult:
        """데모의 {name, checked} 장보기 데이터를 새 구조로 옮깁니다. 원문은 legacy_text에 보존합니다.

        해석 규칙:
        - name 끝의 수량("양파 1개")을 계획 수량·단위로 분리. 수량이 없으면 1개로 두고 원문을 남김.
        - 사이트 정보가 없으므로 '미지정'.
        - checked=true: 데모에서 체크는 '완료 표시'였으므로 계획 수량 전부 구매 완료로 봅니다.
          단, 구매 날짜와 금액을 알 수 없으므로 가계부 거래는 만들지 않습니다(지출 0원으로 기록하지 않음).
        - checked=false: 구매 완료 0, 장바구니 확인 0.
        - 중복 이름도 합치지 않고 그대로 옮깁니다(손실 방지).
        같은 import_id로 다시 보내면 처음 결과를 그대로 돌려줍니다.
        """
        key = f"legacy:{import_id}"
        with self.repo.lock:
            previous = self.repo.get_request(key)
            if previous is not None:
                kept = [self.repo.get(i) for i in previous]
                return LegacyImportResult(import_id=import_id, items=[i for i in kept if i], already_imported=True)

            created: list[ShoppingItem] = []
            for legacy in items:
                original = legacy.name
                name, qty, unit = split_name_quantity(original)
                name = name[:50] or original[:50]
                planned = qty if qty and qty > 0 else 1
                created.append(
                    self.repo.add(
                        name=name,
                        site=UNASSIGNED,
                        planned_qty=planned,
                        unit=unit or DEFAULT_UNIT,
                        url=None,
                        memo=None,
                        source=ItemSource.legacy,
                        purchased_qty=planned if legacy.checked else 0,
                        legacy_text=original,
                        ingredient_name=find_ingredient(name, ItemSource.legacy),
                    )
                )
            self.repo.save_request(key, [i.id for i in created])
        return LegacyImportResult(import_id=import_id, items=created)

    # ---- 룰 베이스 자동 추가 ----

    def rules(self) -> AutoRules:
        return AutoRules(
            repeat_threshold=REPEAT_THRESHOLD,
            essential_items=list(ESSENTIAL_ITEMS),
            excluded_items=self.repo.list_excluded(),
        )

    def auto_add(self, fridge_items: list[FridgeItemSnapshot]) -> AutoAddResult:
        """소진된 재료 중 필수 품목이거나 반복 구매 횟수가 기준 이상이면 '미지정' 사이트로 1개 추가합니다.

        횟수는 에이밀 구매 기록(장보기·영수증, 취소 제외)으로 셉니다. 냉장고가 add_count를 보내면 더 큰 값을 씁니다.
        """
        essential = {ingredient_key(n) for n in ESSENTIAL_ITEMS}
        excluded = {ingredient_key(n) for n in self.repo.list_excluded()}
        bought = Counter(ingredient_key(e.item_name) for e in budget_service.list_purchases(date.min, date.max))
        pending = {normalize_name(i.ingredient_name or i.name) for i in self.repo.list_items() if not i.done}
        added: list[ShoppingItem] = []
        skipped: list[AutoAddSkip] = []

        for fridge_item in fridge_items:
            name = normalize_text(fridge_item.name)
            key = ingredient_key(name)
            times = max(fridge_item.add_count, bought[key])
            if fridge_item.remaining > 0:
                continue
            if key in excluded:
                skipped.append(AutoAddSkip(name=name, reason="excluded"))
                continue
            is_essential = key in essential
            if not (is_essential or times >= REPEAT_THRESHOLD):
                skipped.append(AutoAddSkip(name=name, reason="rule_not_matched"))
                continue
            reason = "필수 품목 소진" if is_essential else f"{times}회 반복 구매 재료 소진"
            if key in pending:
                skipped.append(AutoAddSkip(name=name, reason="already_in_list"))
                continue
            item, created = self.add_item(
                ShoppingItemCreate(name=name, planned_qty=1, memo=reason, source=ItemSource.auto)
            )
            if created:
                added.append(item)
                pending.add(key)
            else:
                skipped.append(AutoAddSkip(name=name, reason="already_in_list"))
        return AutoAddResult(added=added, skipped=skipped)

    # ---- AI 추천: 구매 기록 + 냉장고 재고 ----

    def recommend(self, limit: int = 5) -> RecommendationList:
        """최근 3개월 구매 기록에서 다시 살 만한 재료를 냉장고 재고에 맞춰 고릅니다 (LLM 호출 없음).

        - 냉장고에 충분히 있으면 빼고, 없거나 조금 남았거나 소비기한이 임박하면 이유와 함께 추천
        - 이미 '살 것'에 있거나 7일 안에 산 재료는 빼기 (예전 화면 규칙 그대로)
        """
        today = date.today()
        start = date(today.year - (today.month <= 2), (today.month - 3) % 12 + 1, 1)
        records = budget_service.list_purchases(start, today, None)
        stock = fridge_stock()
        fridge: dict[str, dict] = {}
        for item in stock or []:
            entry = fridge.setdefault(ingredient_key(item.name), {"amount": 0.0, "expires_on": None})
            entry["amount"] += item.amount
            if item.expires_on and (entry["expires_on"] is None or item.expires_on < entry["expires_on"]):
                entry["expires_on"] = item.expires_on
        to_buy = {ingredient_key(i.name) for i in self.repo.list_items() if not i.done}
        candidates: dict[tuple[str, str], dict] = {}
        for record in sorted(records, key=lambda e: (e.spent_on, e.id), reverse=True):
            name = (record.item_name or "").strip()
            if not name or ingredient_key(name) in to_buy:
                continue
            site = UNASSIGNED  # 마트 구분 없음: 같은 재료는 어디서 샀든 하나로 셈
            key = (site, ingredient_key(name))
            if key in candidates:
                candidates[key]["count"] += 1
                continue
            candidates[key] = {"name": name, "site": site, "count": 1, "last_date": record.spent_on,
                               "quantity": record.quantity if record.quantity and record.quantity > 0 else 1,
                               "unit": record.unit or DEFAULT_UNIT}
        ranked = []
        for c in candidates.values():
            if (today - c["last_date"]).days < 7:
                continue
            have = fridge.get(ingredient_key(c["name"]))
            priority, in_fridge = 0, None
            if stock is None:
                reason = f"최근 3개월 {c['count']}회 구매"
                priority = 1
            elif not have or have["amount"] <= 0:
                reason = "냉장고에 없어요"
            else:
                in_fridge = round(have["amount"], 2)
                days = (have["expires_on"] - today).days if have["expires_on"] else None
                if days is not None and days <= 2:
                    reason = "냉장고에 있지만 소비기한이 지났어요" if days < 0 else f"냉장고에 있지만 소비기한이 {days}일 남았어요"
                    priority = 1
                elif have["amount"] < c["quantity"] / 2:
                    reason = f"냉장고에 {fmt_qty(in_fridge)}{c['unit']}만 남았어요"
                    priority = 2
                else:
                    continue  # 냉장고에 충분히 있음
            ranked.append((priority, -c["count"], -c["last_date"].toordinal(),
                           Recommendation(**c, reason=reason, in_fridge=in_fridge)))
        ranked.sort(key=lambda r: r[:3])
        return RecommendationList(items=[r[3] for r in ranked[:limit]], fridge_checked=stock is not None)

    def exclude(self, name: str) -> list[str]:
        self.repo.add_excluded(normalize_name(name))
        return self.repo.list_excluded()

    def unexclude(self, name: str) -> bool:
        return self.repo.remove_excluded(normalize_name(name))


service = ShoppingService(repository)

__all__ = ["service", "ShoppingService", "ShoppingItemNotFound", "ShoppingError", "ExpenseNotFound", "fmt_qty"]
