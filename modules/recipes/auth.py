"""기존 Supabase 로그인 쿠키/Bearer 검증. 클라이언트 user_id는 사용하지 않음."""
from fastapi import HTTPException, Request, Response
from shared.supabase_account import ACCESS_COOKIE, REFRESH_COOKIE, authenticated_user, configuration, get_user
from .config import RecipeError


def optional_user(request: Request, response: Response) -> str | None:
    token = None
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token and not (request.cookies.get(ACCESS_COOKIE) or request.cookies.get(REFRESH_COOKIE)):
        return None
    try:
        config = configuration()
        if config is None:
            raise RecipeError("Supabase 인증 설정을 확인해 주세요.")
        return get_user(config,token).id if token else authenticated_user(request,response,config).id
    except HTTPException as error:
        raise RecipeError("로그인이 만료됐어요. 다시 로그인해 주세요.",
                          401 if error.status_code in (401, 403) else 503) from None
