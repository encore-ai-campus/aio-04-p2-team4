"""Supabase (PostgreSQL) implementation of the budget repository interface."""
from datetime import date
from threading import RLock
from uuid import UUID

from shared.database import connection
from .schemas import Expense, ExpenseKind, Member


class PostgresBudgetRepository:
    lock = RLock()

    def get_budget(self, month: str) -> int | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select amount from public.monthly_budgets where month=%s", (month,))
            row = cur.fetchone()
            return row["amount"] if row else None

    def set_budget(self, month: str, amount: int) -> None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""insert into public.monthly_budgets(month,amount) values(%s,%s)
                on conflict(fridge_id,month) do update set amount=excluded.amount,updated_at=now()""", (month, amount))

    def list_members(self) -> list[Member]:
        """로그인한 냉장고의 구성원 (DB 함수 aimeal.fridge_people: 팀 테이블을 이 냉장고 것만 읽음)"""
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select id, name, active from aimeal.fridge_people()")
            return [Member.model_validate(row) for row in cur.fetchall()]

    def list_expenses(self, month: str) -> list[Expense]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select * from public.expenses where to_char(spent_on,'YYYY-MM')=%s order by id", (month,))
            return [Expense.model_validate(row) for row in cur.fetchall()]

    def list_all_expenses(self) -> list[Expense]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select * from public.expenses order by id")
            return [Expense.model_validate(row) for row in cur.fetchall()]

    def get_expense(self, expense_id: int) -> Expense | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select * from public.expenses where id=%s", (expense_id,))
            row = cur.fetchone()
            return Expense.model_validate(row) if row else None

    def add_expense(self, *, kind: ExpenseKind, item_name: str, amount: int | None,
                    spent_on: date, memo: str | None, shopping_item_id: int | None = None,
                    site: str | None = None, site_code: str | None = None,
                    quantity: float | None = None, unit: str | None = None,
                    receipt_id: int | None = None, receipt_line_id: int | None = None,
                    raw_name: str | None = None, paid_by: UUID | None = None) -> Expense:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""insert into public.expenses
                (kind,item_name,amount,spent_on,memo,shopping_item_id,site,site_code,
                 quantity,unit,receipt_id,receipt_line_id,raw_name,paid_by)
                values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,coalesce(%s,aimeal.current_user_id())) returning *""",
                (kind.value,item_name,amount,spent_on,memo,shopping_item_id,site,site_code,
                 quantity,unit,receipt_id,receipt_line_id,raw_name,paid_by))
            return Expense.model_validate(cur.fetchone())

    def save_expense(self, expense: Expense) -> Expense:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""update public.expenses set kind=%s,item_name=%s,amount=%s,spent_on=%s,
                memo=%s,cancelled=%s,shopping_item_id=%s,site=%s,site_code=%s,quantity=%s,
                unit=%s,receipt_id=%s,receipt_line_id=%s,raw_name=%s,paid_by=%s,updated_at=now()
                where id=%s returning *""",
                (expense.kind.value,expense.item_name,expense.amount,expense.spent_on,expense.memo,
                 expense.cancelled,expense.shopping_item_id,expense.site,expense.site_code,
                 expense.quantity,expense.unit,expense.receipt_id,expense.receipt_line_id,
                 expense.raw_name,expense.paid_by,expense.id))
            row = cur.fetchone()
            if row is None:
                raise KeyError(expense.id)
            return Expense.model_validate(row)
