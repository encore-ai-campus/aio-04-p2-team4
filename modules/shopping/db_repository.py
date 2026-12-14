"""Supabase (PostgreSQL) implementation of the shopping repository interface."""
from datetime import datetime
from threading import RLock
from typing import Any

from psycopg.types.json import Jsonb
from fastapi.encoders import jsonable_encoder

from shared.database import connection, next_id
from .repository import PendingAction
from .schemas import ItemSource, ShoppingItem


class PostgresShoppingRepository:
    lock = RLock()

    def list_items(self) -> list[ShoppingItem]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select * from public.shopping_items order by id")
            return [ShoppingItem.model_validate(row) for row in cur.fetchall()]

    def get(self, item_id: int) -> ShoppingItem | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select * from public.shopping_items where id=%s", (item_id,))
            row = cur.fetchone()
            return ShoppingItem.model_validate(row) if row else None

    def add(self, *, name: str, site: str, planned_qty: float, unit: str,
            url: str | None, memo: str | None, source: ItemSource,
            purchased_qty: float = 0, legacy_text: str | None = None,
            ingredient_name: str | None = None) -> ShoppingItem:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""insert into public.shopping_items
                (name,ingredient_name,site,planned_qty,unit,url,memo,source,purchased_qty,legacy_text)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
                (name, ingredient_name, site, planned_qty, unit, url, memo, source.value, purchased_qty, legacy_text))
            return ShoppingItem.model_validate(cur.fetchone())

    def save(self, item: ShoppingItem) -> ShoppingItem:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""update public.shopping_items set name=%s,ingredient_name=%s,site=%s,planned_qty=%s,unit=%s,
                cart_qty=%s,purchased_qty=%s,url=%s,memo=%s,source=%s,legacy_text=%s,
                on_hold=%s,updated_at=now() where id=%s returning *""",
                (item.name,item.ingredient_name,item.site,item.planned_qty,item.unit,item.cart_qty,item.purchased_qty,
                 item.url,item.memo,item.source.value,item.legacy_text,item.on_hold,item.id))
            row = cur.fetchone()
            if row is None:
                raise KeyError(item.id)
            return ShoppingItem.model_validate(row)

    def delete(self, item_id: int) -> bool:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("delete from public.shopping_items where id=%s", (item_id,))
            return cur.rowcount > 0

    def get_request(self, request_id: str) -> Any | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select result from public.request_ids where scope='shopping' and request_id=%s", (request_id,))
            row = cur.fetchone()
            return row["result"] if row else None

    def save_request(self, request_id: str, result: Any) -> None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""insert into public.request_ids(scope,request_id,result) values('shopping',%s,%s)
                on conflict(fridge_id,scope,request_id) do nothing""", (request_id, Jsonb(result)))

    def add_pending(self, action: PendingAction) -> None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""insert into public.shopping_pending_actions
                (token,kind,item_id,quantity,amount,created_at,expires_at,status,result)
                values(%s,%s,%s,%s,%s,%s,%s,%s,%s)
                on conflict(token) do update set status=excluded.status,result=excluded.result""",
                (action.token, action.kind, action.item_id, action.quantity, action.amount,
                 action.created_at, action.expires_at, action.status, Jsonb(jsonable_encoder(action.result))))

    def get_pending(self, token: str, *, for_update=False) -> PendingAction | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select * from public.shopping_pending_actions where token=%s" + (" for update" if for_update else ""), (token,))
            row = cur.fetchone()
            if row:
                row["created_at"] = row["created_at"].replace(tzinfo=None)
                row["expires_at"] = row["expires_at"].replace(tzinfo=None)
                row["quantity"] = float(row["quantity"]) if row["quantity"] is not None else None
                row.pop("fridge_id", None)
            return PendingAction(**row) if row else None

    def list_excluded(self) -> list[str]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select name_key from public.shopping_exclusions order by name_key")
            return [r["name_key"] for r in cur.fetchall()]

    def add_excluded(self, key: str) -> None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("insert into public.shopping_exclusions(name_key) values(%s) on conflict do nothing", (key,))

    def remove_excluded(self, key: str) -> bool:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("delete from public.shopping_exclusions where name_key=%s", (key,))
            return cur.rowcount > 0
