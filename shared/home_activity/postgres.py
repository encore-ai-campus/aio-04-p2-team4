"""PostgreSQL connection, bound parameters and UUID-aware result rows.

Compatibility views keep the existing API field names stable. The physical
tables are profiles and fridge_ingredients, with UUID identity and audit fields.
"""
import re
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from psycopg.rows import tuple_row

from shared.database import pool as shared_pool


def scalar(value):
    if isinstance(value, UUID): return str(value)
    if isinstance(value, Decimal): return float(value)
    if isinstance(value, datetime): return value.isoformat(timespec='microseconds')
    if isinstance(value, date): return value.isoformat()
    return value


class Row(dict):
    def __getitem__(self, key):
        return tuple(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


class Result:
    def __init__(self, cursor, inserted=False):
        self.cursor = cursor
        self.rowcount = cursor.rowcount
        self.inserted_id = self.fetchone()[0] if inserted and cursor.rowcount else None

    def fetchone(self):
        row = self.cursor.fetchone()
        if row is None: return None
        return Row(zip((col.name for col in self.cursor.description), map(scalar, row)))

    def fetchall(self): return list(self)

    def __iter__(self):
        while (row := self.fetchone()) is not None: yield row


ID_TABLES = {'users','profiles','fridges','inventory','fridge_ingredients',
             'invitations','shopping','expenses','consumptions','activities',
             'conversations','messages','receipt_items'}


class Database:
    dialect = 'postgresql'

    def __init__(self, url):
        if not isinstance(url,str) or not url.strip():
            raise ValueError('A PostgreSQL DATABASE_URL is required')
        # 재사용 연결(shared.database.pool)을 빌려 쓴다: 새 연결은 약 0.55초가 걸려 홈이 느려졌음.
        # close()에서 돌려주며, 돌려줄 때 아래 세션 설정과 set_actor 값은 모두 지워진다.
        # 넘겨받은 주소(url)의 pool: 시험용 임시 DB면 그 DB로, 실제 서비스면 .env의 Supabase로
        self._pool = shared_pool(url)
        self.connection = self._pool.getconn()
        self.connection.autocommit = True
        self.connection.row_factory = tuple_row
        self.connection._aimeal_session_dirty = True  # 돌려줄 때 세션 설정 지우기 (shared.database._reset)
        self.actor = None
        # 시간대 UTC + 팀 테이블 연결 공간(aimeal_home)을 먼저 본다 (DB 왕복 1번으로)
        self.connection.execute("SET TIME ZONE 'UTC'; SET search_path TO aimeal_home, public, extensions")

    def set_actor(self, uid):
        self.actor = str(uid)
        self.connection.execute("SELECT set_config('aimeal.actor_id', %s, false)", (self.actor,))

    def execute(self, sql, parameters=()):
        # Statements use PostgreSQL syntax and psycopg %s bound parameters.
        sql = sql.strip().rstrip(';')
        insert = re.match(r'INSERT INTO (\w+)', sql, re.I)
        returning = bool(insert and insert[1] in ID_TABLES and 'RETURNING' not in sql.upper())
        if returning: sql += ' RETURNING id'
        parameters=tuple(Decimal(str(value)) if type(value) is float else value for value in parameters)
        cursor = self.connection.cursor(row_factory=tuple_row).execute(sql, parameters or None)
        if sql == 'BEGIN':
            # Serialize application writes; do not hold transactions while
            # waiting for the AI provider or for a user's confirmation.
            self.connection.execute('SELECT pg_advisory_xact_lock(786392402)')
        return Result(cursor, returning)

    def executemany(self, sql, values):
        for value in values: self.execute(sql, value)

    def execute_script(self, sql): self.connection.execute(sql)
    def close(self):
        if self.connection is not None:
            self._pool.putconn(self.connection)
            self.connection = None


