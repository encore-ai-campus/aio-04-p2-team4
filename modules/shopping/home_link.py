"""홈(냉장고 대화·첫 화면)에 장보기 목록과 이번 달 예산을 알려 주는 연결.

홈은 예전 데모의 표 이름(shopping, budgets, expenses)을 찾았지만 Supabase에는 없고,
실제 데이터는 정민 담당 aimeal 스키마(shopping_items, monthly_budgets, expenses)에 있다.
홈의 DB 연결(shared.home_activity.postgres.Database)을 그대로 받아 냉장고 id로 직접 거른다.
"""
from datetime import date

from modules.budget.service import DEFAULT_MONTHLY_BUDGET


def pending_shopping(db, fid, limit=30):
    """'살 것' 목록: 다 사지 않았고 보류가 아닌 항목 (장보기 화면의 '살 것'과 같은 기준)"""
    rows = db.execute(
        """SELECT name, planned_qty - purchased_qty AS amount, unit FROM public.shopping_items
           WHERE fridge_id=%s AND purchased_qty < planned_qty AND NOT on_hold ORDER BY id LIMIT %s""",
        (fid, limit))
    return [dict(row) for row in rows]


def month_budget(db, fid, month):
    """이번 달 예산·지출 (가계부 화면 요약과 같은 기준: 예산 미설정이면 기본값, 취소·금액 없는 거래 제외)"""
    year, mon = (int(x) for x in month.split('-'))
    start = date(year, mon, 1)
    end = date(year + (mon == 12), mon % 12 + 1, 1)
    row = db.execute(
        """SELECT (SELECT amount FROM public.monthly_budgets WHERE fridge_id=%s AND month=%s) AS budget,
                  (SELECT coalesce(sum(amount), 0) FROM public.expenses
                   WHERE fridge_id=%s AND NOT cancelled AND amount IS NOT NULL
                     AND spent_on >= %s AND spent_on < %s) AS spent""",
        (fid, month, fid, start, end)).fetchone()
    budget = row['budget'] if row['budget'] is not None else DEFAULT_MONTHLY_BUDGET
    spent = int(row['spent'] or 0)
    return {'month': month, 'amount': budget, 'spent': spent, 'remaining': budget - spent}
