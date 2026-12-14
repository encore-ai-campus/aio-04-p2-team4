"""장보기 API 요청·응답 모델.

사이트별 장보기: 계획 수량 / 장바구니 확인 수량 / 구매 완료 수량을 따로 저장합니다.
- 장바구니 확인 수량: 사용자가 "해당 사이트 장바구니에 담았다"고 알려준 수량. 구매 완료가 아닙니다.
- 구매 완료 수량: 사용자가 구매를 확인한 수량의 합계. 구매 기록(budget 거래)으로만 늘어납니다.
"""
from datetime import date, datetime
from enum import Enum
from typing import Annotated, Any
from urllib.parse import urlparse

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, computed_field, field_validator

from modules.budget.schemas import Expense
from shared.llm import Turn

from .sites import UNASSIGNED, sites as site_registry

MAX_QUANTITY = 10_000


# 마트 코드: unassigned(미지정) · bmart · kurly · coupang · hanaro · 사용자가 추가한 siteN
SiteCode = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_-]+$", examples=["kurly"])]


def _strict_number(value: Any) -> Any:
    """수량은 JSON 숫자만 허용합니다. 문자열·true/false는 저장하지 않습니다."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("수량은 숫자여야 해요.")
    return value


Quantity = Annotated[
    float,
    BeforeValidator(_strict_number),
    Field(ge=0, le=MAX_QUANTITY, allow_inf_nan=False),
    AfterValidator(lambda v: round(v, 2)),
]
PositiveQuantity = Annotated[
    float,
    BeforeValidator(_strict_number),
    Field(gt=0, le=MAX_QUANTITY, allow_inf_nan=False),
    AfterValidator(lambda v: round(v, 2)),
]
def _strict_amount(value: Any) -> Any:
    """금액은 정수(원)만 허용합니다."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("금액은 원 단위 정수여야 해요.")
    return value


Amount = Annotated[int, BeforeValidator(_strict_amount), Field(ge=0, le=100_000_000)]


def validate_url(value: str | None) -> str | None:
    """상품 링크는 http/https만 허용합니다. 빈 문자열은 링크 없음."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > 500 or any(c.isspace() for c in value):
        raise ValueError("올바른 링크가 아니에요.")
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("링크는 http:// 또는 https://로 시작해야 해요.")
    return value


class ItemSource(str, Enum):
    manual = "manual"  # 장보기 화면에서 직접 입력
    recipe = "recipe"  # 레시피 상세 · 재료 부족에서 담기 (S-17)
    auto = "auto"  # 룰 베이스 자동 추가
    chat = "chat"  # 대화 입력
    legacy = "legacy"  # 이전 {name, checked} 데이터에서 변환


class ItemStatus(str, Enum):
    all = "all"
    pending = "pending"  # 아직 다 사지 않았고 보류도 아닌 항목 ('살 것')
    hold = "hold"  # 보류 중 (삭제·구매 완료 아님)
    done = "done"  # 구매 완료 수량이 계획 수량 이상


# ---- 장보기 항목 ----


class ShoppingItemCreate(BaseModel):
    """장보기 항목 추가.

    planned_qty를 비우면 name 끝의 수량("우유 1팩")을 분리해 씁니다. 그래도 없으면 422로 거절합니다.
    """

    name: str = Field(..., min_length=1, max_length=50, examples=["두부"])
    site: SiteCode = UNASSIGNED
    planned_qty: PositiveQuantity | None = Field(None, examples=[3])
    unit: str | None = Field(None, max_length=10, examples=["개"])
    url: str | None = None
    memo: str | None = Field(None, max_length=100)
    source: ItemSource = ItemSource.manual
    ingredient_name: str | None = Field(None, max_length=50, description="정리된 재료명. 비우면 품목 이름에서 찾고, 모르면 비워 둠")

    _check_url = field_validator("url")(validate_url)


class ShoppingItemUpdate(BaseModel):
    """보낸 값만 바뀝니다. url·memo에 null을 보내면 지웁니다. 구매 완료 수량은 구매 기록으로만 바뀝니다."""

    name: str | None = Field(None, min_length=1, max_length=50)
    site: SiteCode | None = None
    planned_qty: PositiveQuantity | None = None
    unit: str | None = Field(None, min_length=1, max_length=10)
    cart_qty: Quantity | None = None
    on_hold: bool | None = Field(None, description="true: 보류(살 것 맨 아래로), false: 다시 살 것에 넣기")
    url: str | None = None
    memo: str | None = Field(None, max_length=100)

    _check_url = field_validator("url")(validate_url)


class ShoppingItem(BaseModel):
    id: int
    name: str
    ingredient_name: str | None = None  # 정리된 재료명 (계란 → 달걀). 냉장고·레시피의 ingredient_name과 같은 뜻
    site: str
    planned_qty: float
    unit: str
    cart_qty: float = 0
    purchased_qty: float = 0
    url: str | None = None
    memo: str | None = None
    source: ItemSource
    legacy_text: str | None = None  # 이전 데이터 원문 (변환 시 보존)
    on_hold: bool = False  # 보류: 삭제·구매 완료가 아니며 '살 것' 맨 아래에 표시
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def site_label(self) -> str:
        return site_registry.label(self.site)

    @computed_field
    @property
    def site_short_label(self) -> str:
        return site_registry.short_label(self.site)

    @computed_field
    @property
    def remaining_to_buy(self) -> float:
        """아직 구매하지 않은 수량 = 계획 − 구매 완료."""
        return round(max(self.planned_qty - self.purchased_qty, 0), 2)

    @computed_field
    @property
    def to_add_to_cart(self) -> float:
        """장바구니에 더 담을 수량 = 계획 − 구매 완료 − 장바구니 확인."""
        return round(max(self.planned_qty - self.purchased_qty - self.cart_qty, 0), 2)

    @computed_field
    @property
    def done(self) -> bool:
        return self.purchased_qty >= self.planned_qty


class ShoppingItemList(BaseModel):
    items: list[ShoppingItem]
    total: int
    pending: int  # 살 것 (보류 제외)
    hold: int
    done: int


class AddItemResult(BaseModel):
    """같은 사이트에 같은 이름의 미완료 항목이 있으면 created=False와 기존 항목을 돌려줍니다."""

    item: ShoppingItem
    created: bool


class DeleteResult(BaseModel):
    deleted: int


# ---- 구매 기록 ----


class PurchaseCreate(BaseModel):
    """구매 완료 기록. amount를 비우면 '금액 미입력'으로 남고 가계부 지출에 더하지 않습니다.

    request_id는 화면이 요청마다 만드는 고유값입니다. 같은 값으로 다시 보내면 새로 기록하지 않습니다.
    """

    request_id: str = Field(..., min_length=8, max_length=64)
    quantity: PositiveQuantity
    amount: Amount | None = None
    purchased_on: date | None = None


class PurchaseHistory(BaseModel):
    """구매 기록 탭: 에이밀에 기록한 구매(가계부 장보기 거래). 쇼핑몰 주문 내역이 아닙니다."""

    month: str
    site: str | None
    items: list[Expense]  # 최신순, 취소한 기록 제외
    count: int
    recorded_total: int  # 금액을 입력한 구매 합계
    unpriced_count: int
    legacy_done: list[ShoppingItem] = []  # 이전 데이터에서 '완료'였던 항목 (날짜·금액 모름)


# ---- 이전 데이터 변환 ----


class LegacyItem(BaseModel):
    """데모 localStorage(aimeal-page-demo-v1)의 장보기 항목 형식."""

    name: str = Field(..., min_length=1, max_length=100)
    checked: bool = False


class LegacyImport(BaseModel):
    import_id: str = Field(..., min_length=8, max_length=64, description="같은 값으로 두 번 보내면 다시 가져오지 않음")
    items: list[LegacyItem] = Field(..., max_length=500)


class LegacyImportResult(BaseModel):
    import_id: str
    items: list[ShoppingItem]
    already_imported: bool = False


# ---- 대화 ----


class ChatRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=200)
    item_id: int | None = Field(None, description="같은 이름 항목이 여러 개일 때 선택한 항목")
    request_id: str | None = Field(
        None, min_length=8, max_length=64, description="메시지마다 만드는 고유값. '더 담았어'처럼 더하는 요청을 두 번 처리하지 않음"
    )
    history: list[Turn] = Field(default=[], max_length=6, description="앞서 나눈 대화 (LLM이 이어서 이해할 때만 사용, 저장 안 함)")


class ChatChoice(BaseModel):
    item_id: int
    label: str


class ChatConfirmation(BaseModel):
    token: str
    summary: list[str]
    expires_at: datetime


class ParsedCommandOut(BaseModel):
    intent: str
    site: str | None = None
    item: str | None = None
    quantity: float | None = None
    unit: str | None = None
    amount: int | None = None


class ChatResponse(BaseModel):
    status: str  # done | info | needs_confirmation | needs_clarification | not_understood
    message: str
    parsed: ParsedCommandOut
    confirmation: ChatConfirmation | None = None
    choices: list[ChatChoice] = []
    items: list[ShoppingItem] = []
    engine: str = "rule"  # 문장을 해석한 방식: llm | rule


class ConfirmRequest(BaseModel):
    token: str = Field(..., min_length=8, max_length=64)


class ConfirmResult(BaseModel):
    status: str  # applied | already_applied | cancelled
    message: str
    item: ShoppingItem | None = None
    expense_id: int | None = None  # 구매 기록이면 '실행 취소'에 사용


# ---- 룰 베이스 자동 추가 ----


class FridgeItemSnapshot(BaseModel):
    """냉장고 모듈에서 받는 재료 상태. 냉장고 API가 확정되기 전까지 직접 전달합니다."""

    name: str = Field(..., min_length=1, max_length=50)
    remaining: float = Field(..., ge=0, description="현재 남은 수량. 0이면 소진")
    add_count: int = Field(0, ge=0, description="냉장고에 추가된 누적 횟수 (선택). 비워도 에이밀 구매 기록으로 횟수를 셈")


class AutoAddRequest(BaseModel):
    fridge_items: list[FridgeItemSnapshot]


class AutoAddSkip(BaseModel):
    name: str
    reason: str


class AutoAddResult(BaseModel):
    added: list[ShoppingItem]
    skipped: list[AutoAddSkip]


class AutoRules(BaseModel):
    repeat_threshold: int
    essential_items: list[str]
    excluded_items: list[str]


class ExclusionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)


# ---- AI 추천 (구매 기록 + 냉장고 재고) ----


class Recommendation(BaseModel):
    name: str
    site: str  # 마트 코드 (없어졌으면 '미지정')
    quantity: float  # 최근에 산 수량
    unit: str
    count: int  # 최근 3개월 구매 횟수
    last_date: date
    reason: str  # 화면에 보여 줄 추천 이유 (예: 냉장고에 없어요)
    in_fridge: float | None = None  # 냉장고에 남은 양 (없으면 None)


class RecommendationList(BaseModel):
    items: list[Recommendation]
    fridge_checked: bool  # 냉장고 재고를 반영했는지 (냉장고를 못 읽으면 구매 기록만으로 추천)
