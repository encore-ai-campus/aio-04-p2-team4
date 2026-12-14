"""Read-only spending reports over the same Expense records as the budget page."""
from collections import defaultdict
from datetime import date, timedelta
from calendar import monthrange
from typing import Literal

from pydantic import BaseModel

from shared.database import transactional

from .repository import repository
from .schemas import Expense, ExpenseKind
from .service import service

Period = Literal["day", "week", "month"]


class Bucket(BaseModel):
    label: str
    amount: int
    count: int


class SpendingReport(BaseModel):
    period: Period
    start: date
    end: date
    previous_start: date
    previous_end: date
    spent: int
    previous_spent: int
    change: int
    budget: int | None
    remaining: int | None
    transaction_count: int
    unpriced_count: int
    by_day: list[Bucket]
    by_store: list[Bucket]
    by_source: list[Bucket]
    by_member: list[Bucket]  # 낸 사람별. 구성원이 없으면(로그인 전) 빈 목록


def period_bounds(period: Period, anchor: date) -> tuple[date, date, date, date]:
    if period == "day":
        prev = anchor - timedelta(days=1)
        return anchor, anchor, prev, prev
    if period == "week":
        start = anchor - timedelta(days=anchor.weekday())
        return start, start + timedelta(days=6), start - timedelta(days=7), start - timedelta(days=1)
    start = anchor.replace(day=1)
    end = anchor.replace(day=monthrange(anchor.year, anchor.month)[1])
    prev_end = start - timedelta(days=1)
    return start, end, prev_end.replace(day=1), prev_end


def _counted(items: list[Expense], start: date, end: date) -> list[Expense]:
    return [e for e in items if start <= e.spent_on <= end and e.counted]


def _bucket(items: list[Expense], key) -> list[Bucket]:
    values: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for expense in items:
        label = key(expense)
        values[label][0] += expense.amount or 0
        values[label][1] += 1
    return [Bucket(label=label, amount=value[0], count=value[1])
            for label, value in sorted(values.items(), key=lambda pair: (-pair[1][0], pair[0]))]


def _by_member(items: list[Expense]) -> list[Bucket]:
    names = {m.id: m.name for m in service.members()}
    if not names:
        return []
    totals: dict = defaultdict(lambda: [0, 0])
    for expense in items:  # 이름이 같은 사람도 ID로 나눔
        total = totals[expense.paid_by if expense.paid_by in names else None]
        total[0] += expense.amount or 0
        total[1] += 1
    rows = sorted(totals.items(), key=lambda pair: (pair[0] is None, -pair[1][0], str(pair[0])))  # '정하지 않음'은 맨 뒤
    return [Bucket(label=names.get(member, "정하지 않음"), amount=amount, count=count) for member, (amount, count) in rows]


@transactional
def build_report(period: Period, anchor: date | None = None) -> SpendingReport:
    anchor = anchor or date.today()
    start, end, previous_start, previous_end = period_bounds(period, anchor)
    today = date.today()
    # Compare the same elapsed portion of the previous period while the current one is in progress.
    current_end = min(end, today) if start <= today <= end else end
    if start <= today <= end:
        previous_end = min(previous_end, previous_start + (current_end - start))
    items = repository.list_all_expenses()
    current = _counted(items, start, current_end)
    previous = _counted(items, previous_start, previous_end)
    spent = sum(e.amount or 0 for e in current)
    prev_spent = sum(e.amount or 0 for e in previous)
    monthly = service.summary(start.strftime("%Y-%m")) if period == "month" else None
    return SpendingReport(
        period=period, start=start, end=current_end,
        previous_start=previous_start, previous_end=previous_end,
        spent=spent, previous_spent=prev_spent, change=spent - prev_spent,
        budget=monthly.budget if monthly else None,
        remaining=monthly.remaining if monthly else None,
        transaction_count=len(current),
        unpriced_count=sum(1 for e in items if start <= e.spent_on <= current_end
                           and not e.cancelled and e.amount_status == "missing"),
        by_day=_bucket(current, lambda e: e.spent_on.isoformat()),
        by_store=_bucket(current, lambda e: e.site or "직접 기록"),
        by_source=_bucket(current, lambda e: "영수증" if e.kind is ExpenseKind.receipt
                          else "장보기" if e.kind is ExpenseKind.shopping else "직접 기록"),
        by_member=_by_member(current),
    )
