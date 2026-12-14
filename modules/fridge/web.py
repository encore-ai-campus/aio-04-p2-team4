"""냉장고 화면과 정적 파일을 제공합니다."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from shared.login_scope import page_or_login

router = APIRouter(prefix="/fridge", include_in_schema=False)

_fridge_directory = Path(__file__).resolve().parent
_assets = StaticFiles(directory=_fridge_directory / "assets")
_page_files = {
    "index.html",
    "app.js",
    "chat.js",
    "registration.js",
    "pages.js",
    "receipt.js",
    "sharing.js",
    "appearance.js",
    "styles.css",
    "pages.css",
    "tokens.css",
    "routes/fridge.js",
    "routes/fridge.css",
}


@router.api_route("/assets/{filename:path}", methods=["GET", "HEAD"])
async def fridge_asset(filename: str, request: Request) -> Response:
    return await _assets.get_response(filename, request.scope)


@router.get("/")
def fridge_page(request: Request):
    # 로그인하지 않았으면 로그인 화면으로 (로그인 후 돌아옴)
    return page_or_login(request, lambda: FileResponse(_fridge_directory / "index.html"))


@router.get("/{filename:path}")
def fridge_page_file(filename: str) -> FileResponse:
    if filename not in _page_files:
        raise HTTPException(status_code=404)
    return FileResponse(_fridge_directory / filename)
