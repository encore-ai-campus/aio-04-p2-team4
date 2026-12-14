"""Supabase (PostgreSQL) implementation of the receipt repository interface."""
from datetime import datetime
from threading import RLock
from typing import Any

from psycopg.types.json import Jsonb

from shared.database import connection, next_id, transaction
from .schemas import Receipt, ReceiptLine


RECEIPT_FIELDS = (
    "id", "status", "source", "store_raw", "store_site_code", "store_label",
    "purchased_on", "paid_total", "image_sha256", "has_image", "recognizer",
    "recognition_error", "payment_expense_id", "corrected_from", "corrected_to",
    "fridge_decision", "created_at", "updated_at", "confirmed_at", "cancelled_at",
)
LINE_FIELDS = (
    "id", "receipt_id", "sort_order", "kind", "raw_name", "standard_name",
    "standard_name_auto", "brand_product", "size_text", "quantity", "unit",
    "line_amount", "link_mode", "shopping_item_id", "link_qty", "to_fridge",
    "fridge_name", "fridge_qty", "fridge_unit", "fridge_category", "fridge_storage",
    "fridge_status", "purchase_expense_id",
)


# 2026-12-11 추가 칸 (database/migrations/20261211_receipt_non_food_budget.sql).
# DB에 아직 칸이 없으면 저장하지 않고 기본값(포함)으로 동작 → 마이그레이션 전에도 영수증 저장이 깨지지 않게
_NEW_RECEIPT_FIELDS = ("budget_excludes_non_food",)
_present: tuple[str, ...] | None = None


def _receipt_fields(cur) -> tuple[str, ...]:
    global _present
    if _present is None:
        cur.execute("select column_name from information_schema.columns where table_schema='public' and table_name='receipts'"
                    " and column_name = any(%s)", (list(_NEW_RECEIPT_FIELDS),))
        found = {row["column_name"] if isinstance(row, dict) else row[0] for row in cur.fetchall()}
        _present = tuple(f for f in _NEW_RECEIPT_FIELDS if f in found)
    return RECEIPT_FIELDS + _present


def _value(value):
    return value.value if hasattr(value, "value") else value


def _upsert(cur, table: str, fields: tuple[str, ...], values: tuple) -> None:
    columns = ",".join(fields)
    placeholders = ",".join("%s" for _ in fields)
    updates = ",".join(f"{field}=excluded.{field}" for field in fields if field != "id")
    cur.execute(f"insert into public.{table}({columns}) values({placeholders}) "
                f"on conflict(id) do update set {updates}", values)


class PostgresReceiptRepository:
    lock = RLock()

    def new_id(self) -> int:
        return next_id("receipts")

    def new_line_id(self) -> int:
        return next_id("receipt_lines")

    def _with_lines(self, cur, rows: list[dict[str, Any]]) -> list[Receipt]:
        """Load the lines of every given receipt in one query (no per-receipt round trips)."""
        if not rows:
            return []
        lines: dict[int, list[ReceiptLine]] = {row["id"]: [] for row in rows}
        cur.execute("select * from public.receipt_lines where receipt_id = any(%s) order by receipt_id, sort_order",
                    (list(lines),))
        for line in cur.fetchall():
            for field in ("quantity", "link_qty", "fridge_qty"):
                if line[field] is not None:
                    line[field] = float(line[field])
            lines[line["receipt_id"]].append(ReceiptLine.model_validate(line))
        return [Receipt.model_validate({**row, "lines": lines[row["id"]]}) for row in rows]

    def all(self) -> list[Receipt]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select * from public.receipts order by id desc")
            return self._with_lines(cur, cur.fetchall())

    def get(self, receipt_id: int) -> Receipt | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select * from public.receipts where id=%s", (receipt_id,))
            found = self._with_lines(cur, cur.fetchall())
            return found[0] if found else None

    def store_names(self, receipt_ids: list[int]) -> dict[int, str]:
        if not receipt_ids:
            return {}
        # Uses the same authenticated fridge scope/RLS as receipt detail reads.
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""select id, coalesce(nullif(btrim(store_raw),''), nullif(btrim(store_label),'')) as name
                           from public.receipts where id=any(%s)""", (receipt_ids,))
            return {row['id']: row['name'] for row in cur.fetchall() if row['name']}

    def save(self, receipt: Receipt) -> Receipt:
        receipt = receipt.model_copy(update={"updated_at": datetime.now()})
        with transaction() as conn, conn.cursor() as cur:
            fields = _receipt_fields(cur)
            _upsert(cur, "receipts", fields, tuple(_value(getattr(receipt, field)) for field in fields))
            ids = [line.id for line in receipt.lines]
            if ids:
                cur.execute("delete from public.receipt_lines where receipt_id=%s and id <> all(%s)",
                            (receipt.id, ids))
            else:
                cur.execute("delete from public.receipt_lines where receipt_id=%s", (receipt.id,))
            for order, line in enumerate(receipt.lines):
                values = tuple(receipt.id if field == "receipt_id" else order if field == "sort_order"
                               else _value(getattr(line, field)) for field in LINE_FIELDS)
                _upsert(cur, "receipt_lines", LINE_FIELDS, values)
        return receipt

    def delete(self, receipt_id: int) -> None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("delete from public.receipts where id=%s", (receipt_id,))

    def find_by_image(self, sha256: str) -> list[Receipt]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select * from public.receipts where image_sha256=%s", (sha256,))
            return self._with_lines(cur, cur.fetchall())

    def save_image(self, receipt_id: int, data: bytes, content_type: str) -> None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""insert into public.receipt_images(receipt_id,content_type,image_data)
                values(%s,%s,%s) on conflict(receipt_id) do update set
                content_type=excluded.content_type,image_data=excluded.image_data""",
                (receipt_id, content_type, data))

    def get_image(self, receipt_id: int) -> tuple[bytes, str] | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select image_data,content_type from public.receipt_images where receipt_id=%s", (receipt_id,))
            row = cur.fetchone()
            return (bytes(row["image_data"]), row["content_type"]) if row else None

    def get_request(self, key: str) -> Any | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select result from public.request_ids where scope='receipt' and request_id=%s", (key,))
            row = cur.fetchone()
            return row["result"] if row else None

    def save_request(self, key: str, value: Any) -> None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""insert into public.request_ids(scope,request_id,result) values('receipt',%s,%s)
                on conflict(fridge_id,scope,request_id) do nothing""", (key, Jsonb(value)))

    def get_learned_many(self, keys: list[str]) -> dict[str, dict[str, Any]]:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select raw_key,mapping from public.receipt_name_mappings where raw_key = any(%s)", (keys,))
            return {row["raw_key"]: row["mapping"] for row in cur.fetchall()}

    def get_learned(self, key: str) -> dict[str, Any] | None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("select mapping from public.receipt_name_mappings where raw_key=%s", (key,))
            row = cur.fetchone()
            return row["mapping"] if row else None

    def save_learned(self, key: str, value: dict[str, Any]) -> None:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""insert into public.receipt_name_mappings(raw_key,mapping) values(%s,%s)
                on conflict(fridge_id,raw_key) do update set mapping=excluded.mapping,updated_at=now()""",
                (key, Jsonb(value)))
