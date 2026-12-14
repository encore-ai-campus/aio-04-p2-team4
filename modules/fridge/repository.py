"""Read and append inventory records using the existing Supabase schema."""
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from functools import cache
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from dotenv import dotenv_values
from fastapi import HTTPException
from psycopg.rows import dict_row

from .schemas import FridgeItem, FridgeMemo
from .service import plan_consumption

STORAGE = {"frozen": "냉동보관", "refrigerated": "냉장보관", "room_temperature": "실온보관"}
STORAGE_KEYS = {label: key for key, label in STORAGE.items()}


@cache
def local_settings():
    return dotenv_values(Path(__file__).resolve().parents[2] / ".env", encoding="utf-8-sig")


def setting(name):
    value = os.environ.get(name)
    return (value if value is not None else local_settings().get(name) or "").strip()


@contextmanager
def database(write=False):
    try:
        with psycopg.connect(
            setting("DATABASE_URL"), sslmode="require", connect_timeout=5, row_factory=dict_row
        ) as conn:
            conn.read_only = not write
            yield conn
    except psycopg.Error:
        raise HTTPException(503, "냉장고 DB 요청을 처리하지 못했습니다. 연결 설정과 DB 상태를 확인해 주세요.") from None


def select_fridge(conn):
    configured = setting("FRIDGE_ID")
    try:
        if configured:
            row = conn.execute(
                "SELECT id FROM public.fridges WHERE id = %s AND use_yn IS TRUE", (UUID(configured),)
            ).fetchone()
            if row:
                return row["id"]
        else:
            rows = conn.execute("SELECT id FROM public.fridges WHERE use_yn IS TRUE LIMIT 2").fetchall()
            if len(rows) == 1:
                return rows[0]["id"]
    except ValueError:
        pass
    raise HTTPException(503, "활성 냉장고를 하나로 특정할 수 있도록 FRIDGE_ID를 확인해 주세요.")


def select_member(conn, fridge_id):
    configured = setting("FRIDGE_USER_ID")
    try:
        actor = UUID(configured) if configured else None
    except ValueError:
        raise HTTPException(503, "FRIDGE_USER_ID에 올바른 사용자 UUID를 설정해 주세요.") from None
    members = conn.execute(
        """
        SELECT user_id FROM public.fridge_members
        WHERE fridge_id = %s AND use_yn IS TRUE AND (%s::uuid IS NULL OR user_id = %s)
        LIMIT 2
        """, (fridge_id, actor, actor)
    ).fetchall()
    if len(members) != 1:
        raise HTTPException(503, "활성 멤버를 하나로 특정할 수 있도록 FRIDGE_USER_ID를 확인해 주세요.")
    return members[0]["user_id"]


def inventory(conn, fridge_id, lot_id=None):
    rows = conn.execute(
        """
        SELECT stock.lot_id AS id,
               COALESCE(NULLIF(BTRIM(stock.display_name), ''), stock.ingredient_name) AS name,
               stock.total_quantity AS amount, stock.unit, stock.use_by_date AS expires_on,
               stock.storage_method, COALESCE(memos.items, '[]'::jsonb) AS memos
        FROM public.fridge_ingredients_current AS stock
        LEFT JOIN LATERAL (
            SELECT jsonb_agg(jsonb_build_object('id', memo.id, 'text', memo.notes)
                             ORDER BY memo.created_at, memo.id) AS items
            FROM public.fridge_ingredients_notes_by_lot AS memo
            WHERE memo.fridge_id = stock.fridge_id AND memo.lot_id = stock.lot_id
        ) AS memos ON TRUE
        WHERE stock.fridge_id = %s AND (%s::uuid IS NULL OR stock.lot_id = %s)
          AND stock.is_available IS TRUE AND stock.total_quantity > 0
        ORDER BY stock.created_at, stock.lot_id
        """, (fridge_id, lot_id, lot_id)
    ).fetchall()
    for row in rows:
        row["storage_method"] = STORAGE_KEYS[row["storage_method"]]
    return [FridgeItem.model_validate(row) for row in rows]


def list_inventory():
    with database() as conn:
        return inventory(conn, select_fridge(conn))


def append_stock(conn, fridge_id, user_id, lot_id, name, display_name, delta, unit, storage, expiry):
    conn.execute(
        """
        INSERT INTO public.fridge_ingredients
            (fridge_id, created_by, lot_id, ingredient_name, display_name, quantity, unit, storage_method, use_by_date)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (fridge_id, user_id, lot_id, name, display_name, delta, unit, storage, expiry)
    )


def current_stock(conn, fridge_id, lot_id):
    stock = conn.execute(
        """
        SELECT * FROM public.fridge_ingredients_current
        WHERE fridge_id = %s AND lot_id = %s AND is_available IS TRUE AND total_quantity > 0
        """, (fridge_id, lot_id)
    ).fetchone()
    if not stock:
        raise HTTPException(404, "식재료를 찾을 수 없습니다.")
    return stock


def revise_stock(conn, fridge_id, user_id, stock, remaining, expiry):
    append_stock(
        conn, fridge_id, user_id, stock["lot_id"], stock["ingredient_name"], stock["display_name"],
        remaining - stock["total_quantity"], stock["unit"], stock["storage_method"], expiry,
    )


def write_inventory(operation, payload=None, item_id=None, memo_id=None):
    with database(write=True) as conn:
        fridge_id = select_fridge(conn)
        locked = conn.execute(
            "SELECT id FROM public.fridges WHERE id = %s AND use_yn IS TRUE FOR UPDATE", (fridge_id,)
        ).fetchone()
        if not locked:
            raise HTTPException(409, "냉장고 상태가 변경되었습니다. 다시 시도해 주세요.")
        user_id = select_member(conn, fridge_id)

        if operation == "register":
            registered = []
            for item in payload:
                lot_id = uuid4()
                append_stock(conn, fridge_id, user_id, lot_id, item.name, None,
                             Decimal(str(item.amount)), item.unit, STORAGE[item.storage_method], item.expires_on)
                registered.append(inventory(conn, fridge_id, lot_id)[0])
            return registered

        if operation == "consume":
            items = {item.id: item for item in inventory(conn, fridge_id)}
            changes = plan_consumption(items, payload, datetime.now(timezone(timedelta(hours=9))).date())
            if changes is None:
                raise HTTPException(409, "요리에 필요한 식재료의 수량이 부족합니다.")
            for lot_id, remaining in changes.items():
                stock = current_stock(conn, fridge_id, lot_id)
                revise_stock(conn, fridge_id, user_id, stock, remaining, stock["use_by_date"])
            return inventory(conn, fridge_id)

        stock = current_stock(conn, fridge_id, item_id)
        if operation.startswith("memo_"):
            return write_memo(conn, fridge_id, user_id, stock, operation, payload, memo_id)

        available = stock["total_quantity"]
        if operation == "update":
            remaining, expiry = Decimal(str(payload.amount)), payload.expires_on
        else:
            amount = available if operation == "delete" or payload.amount is None else Decimal(str(payload.amount))
            if amount > available:
                raise HTTPException(409, "삭제할 수량이 남아 있는 수량보다 많습니다.")
            remaining, expiry = available - amount, stock["use_by_date"]
        revise_stock(conn, fridge_id, user_id, stock, remaining, expiry)
        if remaining > 0:
            return inventory(conn, fridge_id, item_id)[0]


def write_memo(conn, fridge_id, user_id, stock, operation, payload, memo_id):
    if operation == "memo_add":
        row = conn.execute(
            """
            INSERT INTO public.fridge_ingredients_notes (fridge_id, ingredient_id, created_by, notes)
            VALUES (%s, %s, %s, %s) RETURNING id, notes AS text
            """, (fridge_id, stock["id"], user_id, payload.text)
        ).fetchone()
        return FridgeMemo.model_validate(row)

    existing = conn.execute(
        "SELECT id FROM public.fridge_ingredients_notes_by_lot WHERE fridge_id = %s AND lot_id = %s AND id = %s",
        (fridge_id, stock["lot_id"], memo_id)
    ).fetchone()
    if not existing:
        raise HTTPException(404, "메모를 찾을 수 없습니다.")
    if operation == "memo_delete":
        conn.execute("DELETE FROM public.fridge_ingredients_notes WHERE fridge_id = %s AND id = %s", (fridge_id, memo_id))
    else:
        row = conn.execute(
            "UPDATE public.fridge_ingredients_notes SET notes = %s WHERE fridge_id = %s AND id = %s RETURNING id, notes AS text",
            (payload.text, fridge_id, memo_id)
        ).fetchone()
        return FridgeMemo.model_validate(row)
