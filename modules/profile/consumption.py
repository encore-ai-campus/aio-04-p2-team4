"""Persist ingredient use from completed cooking, and summarize the last 30 days."""

from collections import defaultdict
from collections.abc import Iterable
from contextlib import nullcontext
import math
import sqlite3
import time
from datetime import datetime, timedelta
from shared.home_activity.common import KST

from shared.account_db import account_db


def record_cooking_consumption(
    user_id: int,
    completion_id: str,
    ingredients: Iterable[tuple[str, str, float]],
    *,
    consumed_at: int | None = None,
    connection: sqlite3.Connection | None = None,
) -> None:
    """Record a completed recipe once, optionally in the same transaction as stock updates."""
    if not completion_id.strip():
        raise ValueError("A cooking completion ID is required")
    amounts: dict[tuple[str, str], float] = defaultdict(float)
    for ingredient, unit, amount in ingredients:
        ingredient, unit = ingredient.strip(), unit.strip()
        if not ingredient or not unit or not math.isfinite(amount) or amount <= 0:
            raise ValueError("Every ingredient use needs a name, unit, and positive finite amount")
        amounts[ingredient, unit] += amount
    if any(not math.isfinite(amount) for amount in amounts.values()):
        raise ValueError("The combined ingredient amount must be finite")

    timestamp = int(time.time()) if consumed_at is None else consumed_at
    with account_db() if connection is None else nullcontext(connection) as db:
        # Serialize the existence check and the ingredient inserts for a standalone recording.
        if connection is None:
            db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM cooking_consumptions WHERE user_id = ? AND completion_id = ? LIMIT 1",
            (user_id, completion_id),
        ).fetchone():
            return
        db.executemany(
            """INSERT INTO cooking_consumptions
               (user_id, completion_id, ingredient, unit, amount, consumed_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            [(user_id, completion_id, ingredient, unit, amount, timestamp)
             for (ingredient, unit), amount in amounts.items()],
        )


def consumption_summary(db: sqlite3.Connection, user_id: int, *, limit: int | None = 5) -> list[dict]:
    now = int(time.time())
    start = datetime.now(KST).replace(hour=0,minute=0,second=0,microsecond=0)-timedelta(days=29)
    bounds = (user_id, int(start.timestamp()), now)
    ingredients = db.execute(
        """SELECT ingredient, COUNT(DISTINCT completion_id) AS uses FROM cooking_consumptions
           WHERE user_id = ? AND consumed_at BETWEEN ? AND ?
           GROUP BY ingredient ORDER BY uses DESC, ingredient ASC""" + (" LIMIT ?" if limit is not None else ""),
        (*bounds,limit) if limit is not None else bounds,
    ).fetchall()
    result = []
    for ingredient in ingredients:
        amounts = db.execute(
            """SELECT unit, ROUND(SUM(amount), 6) AS total FROM cooking_consumptions
               WHERE user_id = ? AND consumed_at BETWEEN ? AND ? AND ingredient = ?
               GROUP BY unit ORDER BY unit""",
            (*bounds, ingredient["ingredient"]),
        ).fetchall()
        result.append({
            "name": ingredient["ingredient"], "uses": ingredient["uses"],
            "amounts": [dict(amount) for amount in amounts],
        })
    return result


def statistics_summary(db: sqlite3.Connection, user_id: int) -> dict:
    items = consumption_summary(db, user_id, limit=None)
    today = datetime.now(KST).date()
    return {'period_start':str(today-timedelta(days=29)), 'period_end':str(today),
            'usage_record_count':sum(item['uses'] for item in items),
            'ingredient_kind_count':len(items), 'removal_record_count':None,
            'top_ingredients':items[:5], 'ingredient_totals':sorted(items,key=lambda item:item['name'])}
