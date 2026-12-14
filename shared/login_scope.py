"""로그인한 사용자와 그 사람의 냉장고로 장보기·영수증·가계부·냉장고 API를 한정합니다.

- 로그인은 정한님 마이페이지 로그인(Supabase 쿠키)을 그대로 씁니다 (shared.account_session.current_user).
- 냉장고: 내가 만든 냉장고를 먼저, 없으면 초대받아 함께 쓰는 냉장고. 둘 다 없으면 첫 로그인 때
  "OOO의 냉장고"를 만들고 구성원으로 넣습니다.
- 화면 주소(/page)는 로그인하지 않았으면 로그인 화면으로 보냅니다 (page_or_login).
- DATABASE_URL이 없으면(메모리 저장소, 개발용) 로그인 없이 예전처럼 동작합니다.
"""
from time import monotonic
from urllib.parse import quote
from uuid import UUID

from fastapi import HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from psycopg.rows import tuple_row

from shared.account_session import current_user
from shared.database import enabled, pooled, scoped
from shared.supabase_account import SupabaseUser
from shared.fridge_context import ACTIVE_FRIDGE_COOKIE, authorized_fridge

LOGIN_PAGE = "/api/profile/screen"


_FRIDGE_MEMORY_SECONDS = 300  # 내 냉장고 번호는 자주 바뀌지 않아 5분 기억 (요청마다 DB 왕복 2번 절약)
_fridge_memory: dict[str, tuple[str, float]] = {}


def ensure_fridge(user_id: str) -> str:
    remembered = _fridge_memory.get(user_id)
    if remembered and remembered[1] > monotonic():
        return remembered[0]
    fridge_id = _find_or_create_fridge(user_id)
    _fridge_memory[user_id] = (fridge_id, monotonic() + _FRIDGE_MEMORY_SECONDS)
    return fridge_id


def _find_or_create_fridge(user_id: str) -> str:
    """사용자의 냉장고 id. 없으면 만들고 본인을 구성원으로 넣는다 (동시에 두 번 만들지 않음)."""
    with pooled(row_factory=tuple_row) as conn:
        conn.execute("select pg_advisory_xact_lock(hashtext('aimeal_first_fridge:' || %s))", (user_id,))
        row = conn.execute(
            """select f.id from public.fridges f
               where f.use_yn and (f.created_by = %s or exists (
                 select 1 from public.fridge_members m
                 where m.fridge_id = f.id and m.user_id = %s and m.use_yn))
               order by (f.created_by = %s) desc, f.created_at
               limit 1""", (user_id, user_id, user_id)).fetchone()
        if row:
            return str(row[0])
        profile = conn.execute("select display_name from public.profiles where id = %s", (user_id,)).fetchone()
        if profile is None:
            raise HTTPException(409, "프로필이 없어요. 마이페이지에서 가입을 마쳐 주세요.")
        fridge_id = conn.execute(
            "insert into public.fridges (name, created_by) values (%s, %s) returning id",
            (f"{profile[0]}의 냉장고"[:40], user_id)).fetchone()[0]
        conn.execute("insert into public.fridge_members (fridge_id, user_id) values (%s, %s)", (fridge_id, user_id))
        return str(fridge_id)


def logged_in_user(request: Request, response: Response) -> SupabaseUser:
    user = current_user(request, response)
    if not isinstance(user, SupabaseUser):
        raise HTTPException(401, "로그인이 필요해요.")
    return user


async def login_scope(request: Request, response: Response):
    """API 의존성: 로그인 확인 → 냉장고 찾기(없으면 생성) → 이 요청의 DB 작업을 그 냉장고로 한정."""
    if not enabled() or "/page" in request.url.path or request.url.path.endswith("/status"):
        yield
        return
    user = await run_in_threadpool(logged_in_user, request, response)
    selected = request.cookies.get(ACTIVE_FRIDGE_COOKIE)
    fridge_id = await run_in_threadpool(authorized_fridge, user.id, selected) if selected else await run_in_threadpool(ensure_fridge, user.id)
    with scoped(UUID(user.id), UUID(fridge_id)):
        yield


def page_or_login(request: Request, page):
    """화면 주소: 로그인했으면 화면, 아니면 로그인 화면(로그인 후 돌아옴)."""
    if not enabled():
        return page()
    # 로그인 확인 중 Supabase 토큰을 새로 받으면(1시간마다) 새 쿠키를 여기 담아 화면 응답에 붙인다.
    # 버리면 이미 쓴 예전 토큰만 남아 다음 화면에서 로그인이 풀린다.
    refreshed = Response()
    try:
        logged_in_user(request, refreshed)
    except HTTPException as error:
        if error.status_code != 401:
            raise
        back = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"{LOGIN_PAGE}?next={quote(back, safe='')}", status_code=303)
    result = page()
    result.raw_headers.extend((k, v) for k, v in refreshed.raw_headers if k == b"set-cookie")
    return result
