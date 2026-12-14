"""가계부 데이터 저장소.

DB(shared/database)가 정해지기 전까지 메모리에 저장합니다. 서버를 재시작하면 초기화됩니다.
DB가 정해지면 이 클래스만 같은 메서드로 교체합니다.
"""
from datetime import date, datetime
from threading import RLock
from uuid import UUID

from .schemas import Expense, ExpenseKind, Member


class InMemoryBudgetRepository:
    def __init__(self) -> None:
        self._budgets: dict[str, int] = {}  # "2026-12" -> 예산
        self._expenses: dict[int, Expense] = {}
        self._next_id = 1
        self.members: list[Member] = []  # DB가 없으면 구성원도 없음
        self.lock = RLock()

    # ---- 월 예산 ----

    def get_budget(self, month: str) -> int | None:
        return self._budgets.get(month)

    def set_budget(self, month: str, amount: int) -> None:
        with self.lock:
            self._budgets[month] = amount

    def list_members(self) -> list[Member]:
        return list(self.members)

    # ---- 지출 ----

    def list_expenses(self, month: str) -> list[Expense]:
        with self.lock:
            return [e for e in self._expenses.values() if e.spent_on.strftime("%Y-%m") == month]

    def list_all_expenses(self) -> list[Expense]:
        with self.lock:
            return list(self._expenses.values())

    def get_expense(self, expense_id: int) -> Expense | None:
        return self._expenses.get(expense_id)

    def add_expense(
        self,
        *,
        kind: ExpenseKind,
        item_name: str,
        amount: int | None,
        spent_on: date,
        memo: str | None,
        shopping_item_id: int | None = None,
        site: str | None = None,
        site_code: str | None = None,
        quantity: float | None = None,
        unit: str | None = None,
        receipt_id: int | None = None,
        receipt_line_id: int | None = None,
        raw_name: str | None = None,
        paid_by: UUID | None = None,
    ) -> Expense:
        with self.lock:
            now = datetime.now()
            expense = Expense(
                id=self._next_id,
                kind=kind,
                item_name=item_name,
                amount=amount,
                spent_on=spent_on,
                memo=memo,
                shopping_item_id=shopping_item_id,
                site=site,
                site_code=site_code,
                receipt_id=receipt_id,
                receipt_line_id=receipt_line_id,
                raw_name=raw_name,
                paid_by=paid_by,
                quantity=quantity,
                unit=unit,
                created_at=now,
                updated_at=now,
            )
            self._expenses[expense.id] = expense
            self._next_id += 1
            return expense

    def save_expense(self, expense: Expense) -> Expense:
        with self.lock:
            expense = expense.model_copy(update={"updated_at": datetime.now()})
            self._expenses[expense.id] = expense
            return expense


from shared.database import enabled

if enabled():
    from .db_repository import PostgresBudgetRepository
    repository = PostgresBudgetRepository()
else:
    repository = InMemoryBudgetRepository()
