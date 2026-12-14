"""영수증 요청·응답 모델.

값을 읽지 못하면 None으로 두고 `needs_check`에 '확인 필요' 항목으로 표시합니다. 추측해서 채우지 않습니다.
상품명은 세 층으로 관리합니다.
- raw_name: 영수증 원문 그대로 (예: '푸르밀 건강한 두부 300g'). 바꾸지 않음
- standard_name: 표준 품목명 (예: '두부'). 장보기·추천·냉장고 표시의 기준
- brand_product / size_text: 브랜드·상품명, 용량 (예: '푸르밀 건강한 두부', '300g')
"""
from datetime import date, datetime
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, computed_field

MAX_IMAGE_BYTES = 8 * 1024 * 1024
FRIDGE_CATEGORIES = ["두부류", "육류", "채소", "밀키트", "유제품", "달걀", "과일", "수산물", "양념", "음료", "곡류", "간식", "기타"]


def _strict_number(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("숫자만 입력할 수 있어요.")
    return value


def _strict_int(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("금액은 원 단위 정수여야 해요.")
    return value


Qty = Annotated[float, BeforeValidator(_strict_number), Field(gt=0, le=10_000, allow_inf_nan=False)]
Won = Annotated[int, BeforeValidator(_strict_int), Field(ge=0, le=100_000_000)]
SignedWon = Annotated[int, BeforeValidator(_strict_int), Field(ge=-100_000_000, le=100_000_000)]  # 할인 줄은 음수
Text = Annotated[str, Field(min_length=1, max_length=100)]


class ReceiptSource(str, Enum):
    upload = "upload"  # 영수증 확인 화면에서 사진 올림
    chat_main = "chat_main"  # 메인 채팅 사진 첨부 (연동 예정)
    chat_shopping = "chat_shopping"  # 내 장보기 채팅 사진 첨부 (연동 예정)
    manual = "manual"  # 사용자가 직접 입력
    demo = "demo"  # 화면 확인용 데모 입력 (인식 결과 아님, 화면에 '데모 입력' 표시)


class ReceiptStatus(str, Enum):
    draft = "draft"  # 인식/입력 후 사용자 확인 전 (아직 아무것도 저장 안 됨)
    recognition_failed = "recognition_failed"  # 인식 실패·미연결 → 직접 입력해 계속 가능
    confirmed = "confirmed"  # 확정: 구매 기록·가계부 반영됨
    cancelled = "cancelled"  # 구매 기록 취소: 구매 기록·가계부 거래 모두 취소됨 (기록은 남김)


class LineKind(str, Enum):
    product = "product"  # 상품 (구매 기록 대상)
    discount = "discount"  # 할인 줄 (구매 기록 아님, 합계 비교에만)
    fee = "fee"  # 배송비·봉투 등 (구매 기록 아님)
    non_food = "non_food"  # 먹는 것이 아닌 상품(세제·휴지 등). AI가 자동 제외 → 구매 기록·냉장고·장보기 연결 안 함. kind를 product로 바꾸면 되돌림


class LinkMode(str, Enum):
    unset = "unset"  # 아직 연결할 장보기 항목이 없음. 선택 없이 확정 가능
    item = "item"  # 장보기 항목에 연결 (구매 완료 수량 반영)
    none = "none"  # 장보기 연결 없음 · 계획 없이 구매 (살 것에 추가하지 않음)


class Storage(str, Enum):
    fridge = "냉장"
    freezer = "냉동"
    room = "실온"


class FridgeStatus(str, Enum):
    not_selected = "not_selected"  # 냉장고에 넣기 선택 안 함
    pending_module = "pending_fridge_module"  # 확정됨, 냉장고 모듈 연결 대기 (예전 기록)
    sent = "sent_to_fridge"  # 냉장고 재고에 저장함 (지훈 냉장고 store 사용)
    excluded = "excluded"  # 확정 후 '냉장고 등록 제외'
    cancelled = "cancelled"  # 영수증 취소로 함께 취소


# ---- 줄(상품) ----


class LineFields(BaseModel):
    """영수증에서 읽거나 사용자가 고친 값 (인식 결과 수정 = 이 값을 바꾸는 것)."""

    kind: LineKind = LineKind.product
    raw_name: Text | None = None
    standard_name: Annotated[str, Field(max_length=30)] | None = None
    brand_product: Annotated[str, Field(max_length=60)] | None = None
    size_text: Annotated[str, Field(max_length=20)] | None = None
    quantity: Qty | None = None
    unit: Annotated[str, Field(min_length=1, max_length=10)] | None = None
    line_amount: SignedWon | None = None


class LineCreate(LineFields):
    pass


class LineUpdate(BaseModel):
    """보낸 값만 바뀝니다. 확정 후에는 냉장고 항목(fridge_*, to_fridge)만 바꿀 수 있습니다."""

    kind: LineKind | None = None
    raw_name: Text | None = None
    standard_name: Annotated[str, Field(max_length=30)] | None = None
    brand_product: Annotated[str, Field(max_length=60)] | None = None
    size_text: Annotated[str, Field(max_length=20)] | None = None
    quantity: Qty | None = None
    unit: Annotated[str, Field(min_length=1, max_length=10)] | None = None
    line_amount: SignedWon | None = None
    # 장보기 연결 (확정 전)
    link_mode: LinkMode | None = None
    shopping_item_id: int | None = None
    link_qty: Qty | None = Field(None, description="장보기 항목 단위로 반영할 구매 수량. 단위가 같으면 비워도 됨(=quantity)")
    # 냉장고 (구매와 별도 단계)
    to_fridge: bool | None = None
    fridge_name: Annotated[str, Field(max_length=30)] | None = None
    fridge_qty: Qty | None = None
    fridge_unit: Annotated[str, Field(max_length=10)] | None = None
    fridge_category: str | None = None
    fridge_storage: Storage | None = None


class ReceiptLine(LineFields):
    id: int
    standard_name_auto: bool = False  # 표준 품목명을 키워드로 자동 추출했고 사용자가 아직 고치지 않음
    link_mode: LinkMode = LinkMode.unset
    shopping_item_id: int | None = None
    link_qty: float | None = None
    to_fridge: bool = False
    fridge_name: str | None = None
    fridge_qty: float | None = None
    fridge_unit: str | None = None
    fridge_category: str | None = None
    fridge_storage: Storage | None = None
    fridge_status: FridgeStatus = FridgeStatus.not_selected
    purchase_expense_id: int | None = None  # 확정 후 구매 기록(budget shopping 거래) ID

    @computed_field
    @property
    def needs_check(self) -> list[str]:
        """읽지 못해 확인이 필요한 값."""
        missing = []
        if not self.raw_name:
            missing.append("상품명")
        if self.kind is LineKind.product:
            if self.quantity is None:
                missing.append("수량")
            if not self.unit:
                missing.append("단위")
        if self.line_amount is None:
            missing.append("금액")
        return missing


# ---- 영수증 ----


class PhotoItem(BaseModel):
    """메인 사진 인식(EasyOCR + 규칙)이 찾은 품목 후보. 메인 영수증 패널과 같은 형식."""

    name: Annotated[str, Field(min_length=1, max_length=100)]
    amount: Annotated[float, Field(gt=0, le=10_000, allow_inf_nan=False)] | None = None
    unit: Annotated[str, Field(min_length=1, max_length=10)] | None = None
    total: Annotated[int, Field(ge=0, le=100_000_000)] | None = None


class PhotoReceiptCreate(BaseModel):
    """메인 사진 촬영·첨부로 읽은 결과로 확인 전 영수증 만들기. 사진 파일은 메인(uploads)에만 둡니다."""

    text: Annotated[str, Field(max_length=20_000)] = ""
    items: list[PhotoItem] = Field(default_factory=list, max_length=100)
    image_base64: Annotated[str, Field(max_length=11_500_000)] | None = Field(None, description="사진(base64, data: 접두어 허용). 있으면 이미지 AI가 직접 읽음")
    content_type: Annotated[str, Field(pattern=r"^image/(jpeg|png|webp)$")] | None = None


class ReceiptHeader(BaseModel):
    store_raw: Annotated[str, Field(max_length=60)] | None = None  # 영수증에 적힌 구매처 원문
    purchased_on: date | None = None
    paid_total: Won | None = None  # 실제 결제 총액 (할인·배송비 반영 후). 가계부 지출 1건의 금액


class ReceiptCreate(ReceiptHeader):
    """직접 입력·데모 입력. 데모는 화면 확인용이며 인식 결과로 취급하지 않습니다."""

    source: ReceiptSource = ReceiptSource.manual
    lines: list[LineCreate] = Field(default_factory=list, max_length=100)


class ReceiptUpdate(BaseModel):
    store_raw: Annotated[str, Field(max_length=60)] | None = None
    purchased_on: date | None = None
    paid_total: Won | None = None
    budget_excludes_non_food: bool | None = Field(None, description="true(기본): 가계부에 비식재료 금액을 빼고 보냄, false: 결제 총액 그대로")


class RecognizeRequest(BaseModel):
    """사진 인식 요청. 메인 채팅·내 장보기 채팅의 사진 첨부도 이 형식으로 같은 API를 호출합니다."""

    image_base64: str = Field(..., min_length=16, description="이미지 바이트의 base64 (data: 접두어 허용)")
    content_type: str = Field(..., pattern=r"^image/(jpeg|png|webp)$")
    filename: Annotated[str, Field(max_length=120)] | None = None
    source: ReceiptSource = ReceiptSource.upload


class Receipt(ReceiptHeader):
    id: int
    status: ReceiptStatus
    source: ReceiptSource
    # 구매처(마트) 칸은 쓰지 않음 (2026-12-11). 예전 데이터·DB 칸 호환용으로만 남김
    store_site_code: str | None = None
    store_label: str | None = None
    image_sha256: str | None = None
    has_image: bool = False
    recognizer: str | None = None  # 인식에 쓴 엔진 이름 (없으면 None)
    recognition_error: str | None = None
    lines: list[ReceiptLine] = Field(default_factory=list)
    payment_expense_id: int | None = None  # 가계부 결제 총액 거래
    corrected_from: int | None = None  # 정정으로 새로 만든 영수증이면 원래 영수증 ID
    corrected_to: int | None = None
    # 확정 후 '냉장고에 넣을까요?' 단계: None=아직 안 고름, sent=선택한 상품을 넘김, later=나중에 결정하기
    fridge_decision: Literal["sent", "later"] | None = None
    budget_excludes_non_food: bool = True  # 가계부에 비식재료 금액을 빼고 보낼지 (사용자가 고름, 기본: 빼고 = 미포함)
    created_at: datetime
    updated_at: datetime
    confirmed_at: datetime | None = None
    cancelled_at: datetime | None = None

    @computed_field
    @property
    def items_total(self) -> int | None:
        """영수증 줄 금액 합 (할인·배송비 줄 포함). 하나라도 읽지 못했으면 None."""
        amounts = [line.line_amount for line in self.lines]
        if not amounts or any(a is None for a in amounts):
            return None
        return sum(amounts)

    @computed_field
    @property
    def total_difference(self) -> int | None:
        """결제 총액 − 줄 금액 합. 0이 아니면 화면에 안내 (할인·배송비·반품 등). 가계부에는 결제 총액만 반영."""
        if self.paid_total is None or self.items_total is None:
            return None
        return self.paid_total - self.items_total

    @computed_field
    @property
    def non_food_total(self) -> int | None:
        """비식재료 줄 금액 합. 비식재료 줄 금액을 못 읽었으면
        결제 총액 − (나머지 줄 금액 합)으로 계산 (나머지 줄 금액과 결제 총액을 모두 알 때만). 모르면 None."""
        non_food = [l for l in self.lines if l.kind is LineKind.non_food]
        if not non_food:
            return 0
        if all(l.line_amount is not None for l in non_food):
            return sum(l.line_amount for l in non_food)
        others = [l for l in self.lines if l.kind is not LineKind.non_food]
        if self.paid_total is None or any(l.line_amount is None for l in others):
            return None
        known = sum(l.line_amount for l in non_food if l.line_amount is not None)
        rest = self.paid_total - sum(l.line_amount for l in others) - known
        return known + rest if rest >= 0 else None

    @computed_field
    @property
    def non_food_total_estimated(self) -> bool:
        """비식재료 금액 일부를 결제 총액에서 빼서 계산했는지 (화면 안내용)."""
        return any(l.kind is LineKind.non_food and l.line_amount is None for l in self.lines) and self.non_food_total is not None

    @computed_field
    @property
    def budget_amount(self) -> int | None:
        """가계부에 보낼 금액: 결제 총액, 비식재료 미포함을 골랐으면 결제 총액 − 비식재료 금액."""
        if self.paid_total is None:
            return None
        if not self.budget_excludes_non_food:
            return self.paid_total
        return None if self.non_food_total is None else max(self.paid_total - self.non_food_total, 0)

    @computed_field
    @property
    def needs_check(self) -> list[str]:
        missing = []
        if self.purchased_on is None:
            missing.append("구매 날짜")
        if self.paid_total is None:
            missing.append("결제 총액")
        return missing


# ---- 화면용 보기 (후보 포함) ----


class LinkCandidate(BaseModel):
    item_id: int
    name: str
    site_label: str
    remaining: float
    unit: str
    unit_matches: bool
    on_hold: bool
    reason: str  # '이름 포함' | '지난번 확정 연결' | '표준 품목명 일치'


class LineView(BaseModel):
    line: ReceiptLine
    link_candidates: list[LinkCandidate]
    standard_name_suggestions: list[str]  # 사용자가 눌러야 적용 (자동 적용 안 함)
    learned: dict[str, Any] | None = None  # 같은 원문으로 전에 확정한 값
    linked_item_name: str | None = None  # 연결한 장보기 항목 이름 (다 사서 후보에서 빠져도 표시용)
    linked_item_unit: str | None = None
    name_doubt: bool = False  # AI 확인 없이 사전이 정한 식재료 이름이 수상함 → '확인 필요' 표시 (저장은 막지 않음)
    fridge_ingredient_name: str | None = None
    fridge_ingredient_needs_check: bool = False
    name_note: str | None = None  # 영수증 글자가 잘려 AI가 전체 이름으로 바꿨으면 안내 문구


class ReceiptView(BaseModel):
    receipt: Receipt
    lines: list[LineView]
    duplicate_of: int | None = None  # 같은 영수증을 이미 확정한 경우
    fridge_categories: list[str] = FRIDGE_CATEGORIES
    problems: list[str] = Field(default_factory=list)  # 확정하려면 해결해야 할 것
    warnings: list[str] = Field(default_factory=list)  # 확인을 권하는 것 (저장은 막지 않음). 예: 수상한 식재료 이름


class ReceiptSummary(BaseModel):
    id: int
    status: ReceiptStatus
    source: ReceiptSource
    store_label: str | None
    store_raw: str | None
    purchased_on: date | None
    paid_total: int | None
    line_count: int
    created_at: datetime


# ---- 확정 / 취소 / 정정 ----


class ConfirmRequest(BaseModel):
    request_id: str = Field(..., min_length=8, max_length=64, description="화면이 확정 버튼마다 만드는 고유값. 같은 값은 한 번만 처리")


class FridgeHandoffItem(BaseModel):
    """냉장고 모듈(지훈)에 넘길 형식. 냉장고 API가 정해지면 이 형식으로 전달합니다."""

    receipt_id: int
    receipt_line_id: int
    raw_name: str
    display_name: str
    ingredient_name: str | None = None
    quantity: float
    unit: str
    category: str
    storage: Storage
    purchased_on: date
    store_label: str
    status: FridgeStatus
    expires_on: date | None = None  # 넣을 때 고른 소비기한 (선택)


class ConfirmResult(BaseModel):
    created: bool  # False면 이미 확정된 같은 요청 (중복 생성 없음)
    receipt: Receipt
    payment_expense_id: int
    purchase_expense_ids: list[int]
    fridge_handoff: list[FridgeHandoffItem]
    message: str


class FridgeSendRequest(BaseModel):
    """확정 후 '냉장고에 넣을까요?' 화면에서 체크한 상품 줄. 체크하지 않은 상품은 냉장고 등록 제외(구매 기록은 그대로)."""

    line_ids: list[int] = Field(default_factory=list, max_length=200)
    # 넣을 때 정하는 소비기한 (선택). 줄 id → 날짜. 영수증 기록에는 저장하지 않고 냉장고 재고에만 넣음
    expiry: dict[int, date] = Field(default_factory=dict, max_length=200)
    ingredient_names: dict[int, Annotated[str, Field(min_length=1, max_length=100)]] = Field(default_factory=dict, max_length=200)


class CancelRequest(BaseModel):
    confirm: bool = Field(..., description="true여야 취소 (화면에서 한 번 더 확인)")


# ---- 추천 ----


class Recommendation(BaseModel):
    kind: str  # 'item' (품목 종류) | 'product' (영수증으로 확인한 브랜드·상품)
    standard_name: str
    product_name: str | None = None
    unit: str | None = None
    last_purchased_on: date
    times: int
    site_label: str | None = None
    message: str
    basis: str = "에이밀에 기록한 구매 기준 (쇼핑몰 주문 내역 아님)"


class ProductHistory(BaseModel):
    """영수증으로 확인된 구매 이력 (표준 품목 → 브랜드·상품). 상품 단위 재구매 추천의 근거 데이터."""

    standard_name: str
    brand_product: str | None
    raw_names: list[str]
    size_text: str | None
    unit: str | None
    times: int
    last_purchased_on: date
    last_store_label: str | None
