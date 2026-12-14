"""추천·상세·냉장고·음성 API와 두 단계 웹 화면."""
from pathlib import Path
from threading import BoundedSemaphore
from uuid import UUID
from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
from shared.account_session import verify_browser_origin
from shared.fridge_context import ACTIVE_FRIDGE_COOKIE, remember_fridge
from .auth import optional_user
from .config import RecipeError
from .repository import RecipeRepository
from .schemas import RecommendationRequest
from .service import recommend
from modules.agent.entrypoints import recipe_request
from .speech import MAX_BYTES, transcribe

router = APIRouter(prefix="/api/recipes", tags=["recipes"])
STATIC = Path(__file__).parent / "static"
_requests = BoundedSemaphore(3)
ASSETS = {"recipes.css": "text/css", "recommendations.js": "text/javascript",
          "detail.js": "text/javascript", "common.js": "text/javascript",
          "aimeal_logo.svg": "image/svg+xml", "PretendardVariable.woff2": "font/woff2"}
ASSETS.update({name:"text/javascript" for name in ("audio-capture.js","live-voice.js","pcm-worklet.js")})


def invoke(function, *args, **kwargs):
    try:
        return jsonable_encoder(function(*args, **kwargs))
    except RecipeError as error:
        raise HTTPException(error.status, error.message) from None


@router.get("/status")
def status():
    return {"module": "recipes", "status": "ok"}


@router.get("/page", include_in_schema=False)
def page():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@router.get("/page/detail/{recipe_id}", include_in_schema=False)
def detail_page(recipe_id: UUID):
    return FileResponse(STATIC / "detail.html", headers={"Cache-Control": "no-cache"})


@router.get("/page/{filename}", include_in_schema=False)
def asset(filename: str):
    if filename not in ASSETS:
        raise HTTPException(404)
    return FileResponse(STATIC / filename, media_type=ASSETS[filename], headers={"Cache-Control": "no-cache"})


@router.post("/recommend", dependencies=[Depends(verify_browser_origin)])
def recommendations(data: RecommendationRequest, request: Request, response: Response):
    if not _requests.acquire(blocking=False):
        raise HTTPException(429, "추천 요청을 처리 중이에요. 잠시 후 다시 시도해 주세요.")
    try:
        user_id = invoke(optional_user, request, response)
        if data.fridge_id is None and (selected := request.cookies.get(ACTIVE_FRIDGE_COOKIE)):
            try:
                data = data.model_copy(update={"fridge_id":UUID(selected)})
            except ValueError:
                raise HTTPException(422,"선택한 냉장고를 확인해 주세요.") from None
        result = invoke(recipe_request, data, user_id, recommend)
        # 추천 서비스가 구성원을 확인한 냉장고만 공통 선택에 반영합니다.
        if result.get("mode") == "fridge" and result.get("fridge_id"):
            remember_fridge(request,response,result["fridge_id"])
        return result
    finally:
        _requests.release()


@router.get("/fridges")
def fridges(request: Request, response: Response):
    user_id = invoke(optional_user, request, response)
    if not user_id:
        raise HTTPException(401, "내 냉장고로 추천받으려면 먼저 로그인해 주세요.")
    rows = invoke(RecipeRepository().fridges, user_id)
    selected = request.cookies.get(ACTIVE_FRIDGE_COOKIE)
    for row in rows:
        row["selected"] = row["id"] == selected
    return rows


@router.post("/transcribe", dependencies=[Depends(verify_browser_origin)])
def speech(file: UploadFile = File(...), preview: bool = False):
    try:
        return invoke(transcribe, file.file.read(MAX_BYTES + 1), file.content_type or "", preview)
    finally:
        file.file.close()


@router.get("/{recipe_id}")
def detail(recipe_id: UUID):
    return invoke(RecipeRepository().detail, str(recipe_id))


@router.get("/{recipe_id}/ingredient-availability")
def ingredient_availability(recipe_id: UUID, fridge_id: UUID, request: Request, response: Response):
    user_id=invoke(optional_user, request, response)
    if not user_id:
        raise HTTPException(401,"보유 재료를 확인하려면 먼저 로그인해 주세요.")
    return invoke(RecipeRepository().ingredient_availability,str(recipe_id),str(fridge_id),user_id)
