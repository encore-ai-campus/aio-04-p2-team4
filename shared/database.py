"""Supabase DB 연결 (장보기·영수증·가계부 저장소 공용).

Supabase의 DB는 PostgreSQL이라 psycopg로 직접 연결합니다. 주소는 `.env`의 DATABASE_URL에만 두고
브라우저로 보내지 않습니다. 설정 방법은 docs/integration_readme.md를 참고하세요.
영수증 확정처럼 장보기·구매 기록·가계부를 함께 바꾸는 작업은 transaction()으로 한 번에 처리합니다.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from time import monotonic
import atexit
import os
import threading
from urllib.parse import urlsplit
from uuid import UUID

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row, tuple_row
from psycopg_pool import ConnectionPool


_tx: ContextVar[psycopg.Connection | None] = ContextVar("aimeal_tx", default=None)
_user: ContextVar[UUID | None] = ContextVar("aimeal_user", default=None)
_fridge: ContextVar[UUID | None] = ContextVar("aimeal_fridge", default=None)


def current_fridge() -> UUID | None:
    """지금 요청에서 로그인한 사람이 쓰는 냉장고 (shared.login_scope가 정함)."""
    return _fridge.get()


def current_user_id() -> UUID | None:
    return _user.get()


@contextmanager
def scoped(user_id: UUID | str, fridge_id: UUID | str):
    """이 블록의 장보기·영수증·가계부 기록을 이 사용자·냉장고로 한정합니다.

    DB는 aimeal_app 역할 + 행 보안(RLS)으로 이 냉장고의 행만 보여 주고 저장합니다
    (database/20261209_login_fridge_scope.sql).
    """
    user_token = _user.set(UUID(str(user_id)))
    fridge_token = _fridge.set(UUID(str(fridge_id)))
    try:
        yield
    finally:
        _fridge.reset(fridge_token)
        _user.reset(user_token)


@contextmanager
def acting_as(user_id: UUID | str | None):
    """이 블록에서 저장하는 기록의 created_by·updated_by를 이 사용자로 남깁니다.

    로그인 기능이 연결되면 요청마다 로그인한 사용자로 감쌉니다. 화면이 보낸 값을 그대로 넣지 마세요.
    """
    token = _user.set(UUID(str(user_id)) if user_id else None)
    try:
        yield
    finally:
        _user.reset(token)


def _tell_user(conn: psycopg.Connection) -> None:
    """DB에 현재 사용자를 알림. 트랜잭션 안에서만 유지되어 pooler의 다음 연결로 넘어가지 않음"""
    user = str(_user.get() or "")
    if getattr(conn, "_aimeal_user", "") != user:
        conn.execute("select set_config('aimeal.user_id', %s, true)", (user,))
        conn._aimeal_user = user
    fridge = str(_fridge.get() or "")
    if fridge and getattr(conn, "_aimeal_fridge", "") != fridge:
        # 이 트랜잭션 동안만: 로그인한 냉장고의 행만 보이는 역할로 바꿈 (pooler의 다음 연결로 넘어가지 않음)
        conn.execute("select set_config('aimeal.fridge_id', %s, true)", (fridge,))
        conn.execute("set local role aimeal_app")
        conn._aimeal_fridge = fridge


def database_url() -> str | None:
    value = os.environ.get("DATABASE_URL")
    if value:
        return value
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.strip().startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


def enabled() -> bool:
    return bool(database_url())


# ── 연결 재사용(pool) ───────────────────────────────────────────────
# DB(싱가포르)에 새로 연결하는 데 약 0.55초가 걸려 요청마다 연결하면 화면이 느려진다.
# 한 번 만든 연결을 돌려받아 다시 쓴다. 돌려받을 때 세션 설정(역할·사용자 표시 등)은 모두 지운다.
POOL_MAX = int(os.environ.get("AIMEAL_DB_POOL_MAX", "5"))  # Supabase 무료 세션 연결 수가 적어 작게
_IDLE_CHECK_SECONDS = 30
_pools: dict[str, ConnectionPool] = {}  # DB 주소마다 하나 (시험용 임시 DB가 Supabase pool을 쓰지 않게)
_POOLS_MAX = 4  # 시험처럼 주소가 계속 바뀌면 오래된 pool부터 닫음. 실제 서비스는 주소 하나
_pool_lock = threading.Lock()


def _check(conn: psycopg.Connection) -> None:
    """오래 쉬던 연결만 살아 있는지 확인 (매번 확인하면 왕복 시간이 다시 든다)"""
    if monotonic() - getattr(conn, "_aimeal_used", 0) > _IDLE_CHECK_SECONDS:
        conn.execute("select 1")


def _reset(conn: psycopg.Connection) -> None:
    """돌려받은 연결을 처음 상태로: 다음 사람에게 이전 사용자·역할·설정이 넘어가지 않게"""
    conn.autocommit = True
    # 트랜잭션 안에서만 쓴 설정(set local, set_config(..., true))은 이미 사라졌으므로
    # 세션 설정을 바꾼 연결(홈 DB: 시간대·search_path·기록한 사람)만 지운다 (DB 왕복 1번 절약)
    if getattr(conn, "_aimeal_session_dirty", False):
        conn.execute("reset all; reset role")
        conn._aimeal_session_dirty = False
    conn.row_factory = tuple_row
    conn._aimeal_user = conn._aimeal_fridge = ""
    conn._aimeal_used = monotonic()


def _ssl_option(url: str) -> dict:
    """주소에 sslmode가 있으면 그대로. 없으면 이 컴퓨터 안의 DB만 SSL 선택, 나머지(Supabase)는 필수.
    URL 형식(postgresql://...)과 key=value 형식(host=... dbname=...)을 모두 읽는다."""
    info = conninfo_to_dict(url)
    if info.get("sslmode"):
        return {}
    local = str(info.get("host") or "") in ("127.0.0.1", "localhost", "::1")
    return {"sslmode": "prefer" if local else "require"}


def pool(url: str | None = None) -> ConnectionPool:
    """이 DB 주소의 재사용 연결 묶음. 주소를 안 주면 지금 설정(DATABASE_URL)의 주소."""
    url = url or database_url()
    if not url:
        raise RuntimeError("Supabase 연결 주소(DATABASE_URL)가 .env에 없어요.")
    found = _pools.get(url)
    if found is not None:
        return found
    with _pool_lock:
        found = _pools.get(url)
        if found is None:
            while len(_pools) >= _POOLS_MAX:
                _pools.pop(next(iter(_pools))).close(timeout=1)
            # prepare_threshold=None: Supabase pooler는 prepared statement를 지원하지 않음
            # Supabase는 SSL 필수. 이 컴퓨터 안의 시험용 DB(127.0.0.1·localhost)만 SSL 없이 연결
            found = ConnectionPool(
                url, name="aimeal", min_size=1, max_size=POOL_MAX, timeout=15,
                max_idle=120, max_lifetime=900, check=_check, reset=_reset,
                kwargs={**_ssl_option(url), "connect_timeout": 8, "prepare_threshold": None, "autocommit": True},
                open=True)
            _pools[url] = found
    return found


def _close_pools() -> None:
    for found in list(_pools.values()):
        found.close(timeout=1)
    _pools.clear()


atexit.register(_close_pools)


@contextmanager
def pooled(*, row_factory=dict_row, autocommit: bool = False):
    """재사용 연결 하나를 빌려 쓴다. autocommit=False면 블록이 끝날 때 저장(오류면 되돌림)."""
    with pool().connection() as conn:
        conn.autocommit = autocommit
        conn.row_factory = row_factory
        conn._aimeal_user = conn._aimeal_fridge = ""
        yield conn


@contextmanager
def connection():
    existing = _tx.get()
    if existing is not None:
        _tell_user(existing)
        yield existing
        return
    with pooled() as conn:
        _tell_user(conn)
        yield conn


@contextmanager
def transaction():
    existing = _tx.get()
    if existing is not None:
        yield existing
        return
    with connection() as conn:
        token = _tx.set(conn)
        try:
            yield conn
        finally:
            _tx.reset(token)


def next_id(table: str) -> int:
    if table not in {"shopping_items", "receipts", "receipt_lines", "expenses"}:
        raise ValueError("Unsupported identity table")
    with connection() as conn, conn.cursor() as cur:
        cur.execute("select nextval(pg_get_serial_sequence(%s, 'id'))", (f"public.{table}",))
        return cur.fetchone()["nextval"]


def transactional(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not enabled():
            return fn(*args, **kwargs)
        with transaction():
            return fn(*args, **kwargs)
    return wrapped
