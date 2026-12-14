"""AImeal 애플리케이션 진입점과 기능별 라우터 등록."""
from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from modules.fridge.router import router as fridge_router
from modules.recipes.router import router as recipes_router
from modules.shopping.router import router as shopping_router
from modules.budget.router import router as budget_router
from modules.activity.router import router as activity_router
from modules.profile.router import router as profile_router
from modules.auth.router import router as auth_router
from modules.home.router import router as home_router
from modules.receipt.router import router as receipt_router
from modules.speech.router import router as speech_router

app = FastAPI(title="AImeal API", version="0.1.0")

for feature_router in (
    fridge_router,
    recipes_router,
    shopping_router,
    budget_router,
    activity_router,
    profile_router,
    auth_router,
    home_router,
    receipt_router,
    speech_router,
):
    app.include_router(feature_router)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    """첫 주소는 홈 화면으로 연결."""
    return RedirectResponse("/aimeal/")


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok"}


# Home/activity UI integration; existing team routers remain registered.
from modules.home.web import install_home_activity
install_home_activity(app)


# 홈·활동 기록이 마이페이지 로그인(Supabase 쿠키)도 알아보도록 연결.
# 요청에 토큰(Authorization)이 있으면 홈의 원래 확인 방식을 그대로 쓴다.
from fastapi import HTTPException, Request, Response

from shared.account_session import verify_browser_origin
from shared.home_activity import dependencies as home_auth
from shared.supabase_account import ACCESS_COOKIE, REFRESH_COOKIE, SessionExpired, authenticated_user, configuration, clear_cookies
from shared.fridge_context import ACTIVE_FRIDGE_COOKIE
from fastapi.responses import JSONResponse


@app.exception_handler(SessionExpired)
async def expired_browser_session(request: Request, error: SessionExpired):
    # Exceptions discard FastAPI's injected Response; clear cookies on the actual error response.
    response = JSONResponse({"detail": error.detail}, status_code=error.status_code)
    clear_cookies(request, response)
    response.delete_cookie(ACTIVE_FRIDGE_COOKIE)
    return response


def _account_cookie_user(request: Request, response: Response):
    """마이페이지 로그인 쿠키로 사용자를 찾는다. 없거나 만료면 None."""
    if not (request.cookies.get(ACCESS_COOKIE) or request.cookies.get(REFRESH_COOKIE)):
        return None
    try:
        config = configuration()
    except HTTPException:
        return None
    if config is None:  # Supabase 키가 없으면 예전 방식 로그인이라 홈과 연결할 수 없음
        return None
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        verify_browser_origin(request)
    try:
        user = authenticated_user(request, response, config)
    except HTTPException as error:
        if error.status_code in (401, 403):
            clear_cookies(request, response)
            response.delete_cookie(ACTIVE_FRIDGE_COOKIE)
            return None
        raise
    return home_auth.CurrentUser(user.id)


def _home_current_user(request: Request, response: Response):
    if home_auth.bearer(request) is None and (user := _account_cookie_user(request, response)):
        return user
    return home_auth.get_current_user(request)


def _home_optional_user(request: Request, response: Response):
    if home_auth.bearer(request) is None:
        return _account_cookie_user(request, response)
    return home_auth.get_optional_user(request)


app.dependency_overrides[home_auth.get_current_user] = _home_current_user
app.dependency_overrides[home_auth.get_optional_user] = _home_optional_user

# 홈 대화·추천 카드도 recipes 모듈의 실제 Supabase 벡터 검색을 사용합니다.
from modules.recipes.integration import install_recipe_integration
install_recipe_integration(app)
