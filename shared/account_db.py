"""SQLite connection and shared account schema."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import unicodedata

_ROOT = Path(__file__).resolve().parents[1]
_SCHEMA = (_ROOT / "database" / "account.sql").read_text(encoding="utf-8")


def nickname_key(name: str) -> str:
    return unicodedata.normalize("NFC", name.strip()).lower()


def _ensure_profile_columns(connection: sqlite3.Connection) -> None:
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(account_users)")}
    if {"allergy_status", "excluded_ingredients", "email_verified"} <= columns:
        return
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(account_users)")}
        if "allergy_status" not in columns:
            connection.execute(
                "ALTER TABLE account_users ADD COLUMN allergy_status TEXT "
                "CHECK (allergy_status IN ('yes', 'no'))"
            )
        if "excluded_ingredients" not in columns:
            connection.execute("ALTER TABLE account_users ADD COLUMN excluded_ingredients TEXT")
        if "email_verified" not in columns:
            connection.execute(
                "ALTER TABLE account_users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0 "
                "CHECK (email_verified IN (0, 1))"
            )


@contextmanager
def account_db() -> Iterator[sqlite3.Connection]:
    path = Path(os.getenv("AIMEAL_ACCOUNT_DB", _ROOT / ".cache" / "accounts.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        connection.create_function("aimeal_nickname_key", 1, nickname_key, deterministic=True)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(_SCHEMA)
        _ensure_profile_columns(connection)
        with connection:
            yield connection
    finally:
        connection.close()
