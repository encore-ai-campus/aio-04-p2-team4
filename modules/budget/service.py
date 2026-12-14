"""가계부 업무 로직: 월 예산, 지출(거래) 기록, 남은 식비 계산.

월 기준: 거래의 spent_on(날짜)의 연-월. 날짜를 비우면 서버 현지 날짜(운영 기준 한국 시간)를 씁니다.
금액 수정은 같은 거래의 amount를 바꾸는 것이라 중복 합산되지 않습니다.
"""
import re
from datetime import date
from uuid import UUID

from shared.database import transactional

from .repository import InMemoryBudgetRepository, repository
from .schemas import BudgetSummary, Expense, ExpenseCreate, ExpenseKind, ExpenseList, ExpenseUpdate, Member

DEFAULT_MONTHLY_BUDGET = 400_000  # 데모 초기 예산과 동일


class ExpenseNotFound(Exception):
    pass


class ExpenseError(ValueError):
    """규칙상 허용되지 않는 변경 (메시지를 사용자에게 보여줌)."""


RECEIPT_LOCKED = "영수증으로 기록한 거래는 영수증 확인 화면에서 정정·취소해 주세요."


def current_month() -> str:
    return date.today().strftime("%Y-%m")


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


class BudgetService:
    def __init__(self, repo: InMemoryBudgetRepository) -> None:
        self.repo = repo

    # ---- 예산 / 요약 ----

    def set_budget(self, month: str, amount: int) -> BudgetSummary:
        """예산 저장 후 남은 식비를 다시 계산해 돌려줍니다 (S-38)."""
        self.repo.set_budget(month, amount)
        return self.summary(month)

    @transactional
    def summary(self, month: str) -> BudgetSummary:
        stored = self.repo.get_budget(month)
        budget = DEFAULT_MONTHLY_BUDGET if stored is None else stored
        expenses = [e for e in self.repo.list_expenses(month) if not e.cancelled]
        counted = [e for e in expenses if e.amount is not None]
        spent = sum(e.amount for e in counted)
        return BudgetSummary(
            month=month,
            budget=budget,
            budget_is_default=stored is None,
            spent=spent,
            remaining=budget - spent,
            usage_rate=round(spent / budget * 100, 1) if budget else 0.0,
            over_budget=spent > budget,
            expense_count=len(counted),
            # 영수증 상품 기록은 결제 총액(영수증 거래)에 이미 포함되므로 '금액 미입력'으로 세지 않음
            unpriced_count=sum(1 for e in expenses if e.amount_status == "missing"),
        )

    # ---- 구성원 ----

    def members(self) -> list[Member]:
        return self.repo.list_members()

    def _check_payer(self, user_id: UUID | None) -> None:
        if user_id is not None and not any(m.id == user_id and m.active for m in self.members()):
            raise ExpenseError("같은 냉장고를 쓰는 사람만 낸 사람으로 고를 수 있어요.")

    # ---- 지출 ----

    def list_expenses(self, month: str, include_cancelled: bool = False) -> ExpenseList:
        items = self.repo.list_expenses(month)
        if not include_cancelled:
            items = [e for e in items if not e.cancelled]
        items.sort(key=lambda e: (e.spent_on, e.id), reverse=True)
        from modules.receipt.display import expenses_with_receipt_stores
        items=expenses_with_receipt_stores(items)
        return ExpenseList(month=month, items=items, total=sum(e.amount for e in items if e.counted))

    def get_expense(self, expense_id: int) -> Expense:
        expense = self.repo.get_expense(expense_id)
        if expense is None:
            raise ExpenseNotFound(expense_id)
        return expense

    @transactional
    def add_manual(self, data: ExpenseCreate) -> Expense:
        self._check_payer(data.paid_by)
        return self.repo.add_expense(
            kind=ExpenseKind.manual,
            item_name=_clean(data.item_name) or data.item_name,
            amount=data.amount,
            spent_on=data.spent_on or date.today(),
            memo=_clean(data.memo),
            paid_by=data.paid_by,
        )

    def update_expense(self, expense_id: int, data: ExpenseUpdate) -> Expense:
        with self.repo.lock:
            expense = self.get_expense(expense_id)
            if expense.cancelled:
                raise ExpenseError("취소된 거래는 수정할 수 없어요.")
            changes = data.model_dump(exclude_unset=True)
            only_payer = expense.kind is ExpenseKind.receipt and set(changes) == {"paid_by"}
            if expense.receipt_id is not None and not only_payer:
                raise ExpenseError(RECEIPT_LOCKED)  # 상품별 금액을 따로 넣으면 결제 총액과 중복 계산됨
            if changes.get("paid_by") != expense.paid_by:
                self._check_payer(changes.get("paid_by"))
            if "amount" in changes and changes["amount"] is None and expense.kind is ExpenseKind.manual:
                raise ExpenseError("직접 입력한 지출은 금액이 필요해요.")
            if expense.kind is ExpenseKind.shopping:
                changes.pop("item_name", None)  # 장보기 구매의 품목명은 장보기 항목 기준
            elif changes.get("item_name") is not None:
                changes["item_name"] = _clean(changes["item_name"])
            if "memo" in changes:
                changes["memo"] = _clean(changes["memo"])
            for key in ("item_name", "spent_on"):
                if key in changes and changes[key] is None:
                    del changes[key]
            return self.repo.save_expense(expense.model_copy(update=changes))

    def cancel_expense(self, expense_id: int, from_receipt: bool = False) -> tuple[Expense, bool]:
        """거래 취소. 이미 취소된 거래면 (거래, False). 장보기 구매는 shopping 서비스를 통해 취소합니다.

        영수증 거래는 receipt 모듈이 영수증 단위로만 취소합니다(from_receipt=True). 한 건만 지우면 결제액·구매 수량이 어긋남.
        """
        with self.repo.lock:
            expense = self.get_expense(expense_id)
            if expense.receipt_id is not None and not from_receipt:
                raise ExpenseError(RECEIPT_LOCKED)
            if expense.cancelled:
                return expense, False
            return self.repo.save_expense(expense.model_copy(update={"cancelled": True})), True

    # ---- 장보기 연동 (shopping 서비스가 호출) ----

    def record_purchase(
        self,
        *,
        shopping_item_id: int | None,
        item_name: str,
        site: str,
        quantity: float,
        unit: str,
        amount: int | None,
        purchased_on: date | None,
        memo: str | None = None,
        site_code: str | None = None,
        receipt_id: int | None = None,
        receipt_line_id: int | None = None,
        raw_name: str | None = None,
    ) -> Expense:
        """구매 기록 1건. shopping_item_id가 없으면 '장보기 연결 없음 · 계획 없이 구매' 기록 (영수증에서만 사용)."""
        return self.repo.add_expense(
            kind=ExpenseKind.shopping,
            item_name=item_name,
            amount=amount,
            spent_on=purchased_on or date.today(),
            memo=memo,
            shopping_item_id=shopping_item_id,
            site=site,
            site_code=site_code,
            quantity=quantity,
            unit=unit,
            receipt_id=receipt_id,
            receipt_line_id=receipt_line_id,
            raw_name=raw_name,
        )

    def record_receipt_payment(
        self, *, receipt_id: int, store_label: str, site_code: str | None, amount: int, paid_on: date,
        paid_by: UUID | None = None
    ) -> Expense:
        """영수증 실제 결제 총액을 지출 1건으로 기록 (receipt 모듈이 호출). 상품별 금액은 지출로 만들지 않음."""
        return self.repo.add_expense(
            kind=ExpenseKind.receipt,
            item_name=f"영수증 · {store_label}" if store_label else "영수증 결제",
            amount=amount,
            spent_on=paid_on,
            memo=None,
            site=store_label,
            site_code=site_code,
            receipt_id=receipt_id,
            paid_by=paid_by,
        )

    def list_purchases(self, start: date, end: date, site_code: str | None = None) -> list[Expense]:
        """장보기 구매 기록(취소 제외)을 날짜 범위로 조회합니다. 최신순. 쇼핑몰 주문 내역이 아니라 에이밀 기록입니다."""
        items = [
            e
            for e in self.repo.list_all_expenses()
            if e.kind is ExpenseKind.shopping
            and not e.cancelled
            and start <= e.spent_on <= end
            and (site_code is None or e.site_code == site_code)
        ]
        items.sort(key=lambda e: (e.spent_on, e.id), reverse=True)
        return items


service = BudgetService(repository)
