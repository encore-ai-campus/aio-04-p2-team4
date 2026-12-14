"""가계부 API 요청·응답 모델.

지출(거래)은 두 종류입니다.
- manual: 가계부에서 직접 입력한 지출. 금액 필수.
- shopping: 장보기 구매 완료 기록. 금액을 모르면 amount=null('금액 미입력')로 두고 지출 합계에 넣지 않습니다.
취소한 거래는 지우지 않고 cancelled=true로 남기며 합계에서 뺍니다.
"""
from datetime import date, datetime
from enum import Enum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, Field, computed_field

MAX_AMOUNT = 100_000_000  # 데모 입력칸 max와 동일 (1억 원)

# "2026-12" 형식의 월
MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


def _strict_amount(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("금액은 원 단위 정수여야 해요.")
    return value


Amount = Annotated[int, BeforeValidator(_strict_amount), Field(ge=0, le=MAX_AMOUNT)]


class ExpenseKind(str, Enum):
    manual = "manual"
    shopping = "shopping"
    receipt = "receipt"  # 영수증 확정 시 실제 결제 총액 1건 (상품별 구매 기록은 shopping 거래로 따로, 금액 없이)


class BudgetUpdate(BaseModel):
    """월 예산 수정 (S-19 예산 저장)."""

    amount: Amount = Field(..., examples=[500000])


class BudgetSummary(BaseModel):
    """식비 가계부 화면 요약 (S-19, S-38). 샘플 값 없이 실제 기록만 계산합니다."""

    month: str
    budget: int
    budget_is_default: bool  # 이 달 예산을 저장한 적 없으면 true (기본 400,000원)
    spent: int  # 금액이 입력된, 취소되지 않은 거래 합계
    remaining: int  # 예산 − 지출 (초과 시 음수)
    usage_rate: float
    over_budget: bool
    expense_count: int  # 합계에 포함된 거래 수
    unpriced_count: int  # 금액 미입력 구매 수 (합계에 포함 안 됨)


class Member(BaseModel):
    """같은 냉장고를 쓰는 사람 (public.fridge_members, profiles)."""

    id: UUID
    name: str
    active: bool = True  # 냉장고에서 나간 사람은 False. 지난 지출의 이름 표시에만 사용


class ExpenseCreate(BaseModel):
    """가계부에서 직접 입력하는 지출."""

    item_name: str = Field(..., min_length=1, max_length=50, examples=["동네 시장 장보기"])
    amount: Amount = Field(..., examples=[12000])
    spent_on: date | None = Field(None, description="지출 날짜. 비우면 오늘(서버 현지 날짜)")
    memo: str | None = Field(None, max_length=100)
    paid_by: UUID | None = Field(None, description="돈을 낸 사람. 비우면 로그인한 사용자")


class ExpenseUpdate(BaseModel):
    """보낸 값만 바뀝니다. amount에 null을 보내면 '금액 미입력'으로 되돌립니다(장보기 구매만)."""

    item_name: str | None = Field(None, min_length=1, max_length=50)
    amount: Amount | None = None
    spent_on: date | None = None
    memo: str | None = Field(None, max_length=100)
    paid_by: UUID | None = None  # null을 보내면 '정하지 않음'


class Expense(BaseModel):
    id: int
    kind: ExpenseKind
    item_name: str
    amount: int | None  # None = 금액 미입력
    spent_on: date
    memo: str | None = None
    cancelled: bool = False
    # 장보기 구매일 때만
    shopping_item_id: int | None = None
    site: str | None = None  # 기록 당시 마트 이름
    site_code: str | None = None  # 장보기 마트 코드 (마트 이름을 바꿔도 조회 가능)
    quantity: float | None = None
    unit: str | None = None
    # 영수증으로 기록한 거래일 때만 (receipt 모듈). 같은 영수증의 결제 1건 + 상품별 구매 기록이 receipt_id로 묶임
    receipt_id: int | None = None
    receipt_line_id: int | None = None
    paid_by: UUID | None = None  # 돈을 낸 사람. 기록한 사람과 다를 수 있음
    raw_name: str | None = None  # 영수증 상품명 원문 (item_name은 표준 품목명)
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def amount_status(self) -> str:
        """entered: 금액 있음 / missing: 금액 미입력 / in_receipt: 영수증 결제 총액에 포함 (따로 입력하지 않음)."""
        if self.amount is not None:
            return "entered"
        return "in_receipt" if self.receipt_id is not None else "missing"

    @computed_field
    @property
    def counted(self) -> bool:
        """월 지출 합계에 들어가는지."""
        return not self.cancelled and self.amount is not None


class ExpenseList(BaseModel):
    month: str
    items: list[Expense]
    total: int  # counted 거래 합계
