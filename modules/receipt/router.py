"""영수증 API (`/api/receipt`) 와 확인 화면 (`/api/receipt/page`).

메인 채팅·내 장보기 채팅의 사진 첨부도 같은 `/recognize`를 호출합니다 (readme '채팅 연동' 참고).
"""
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response, status, Depends, Request

from shared.login_scope import login_scope, page_or_login
from fastapi.responses import FileResponse

from shared import llm

from .schemas import (
    CancelRequest,
    ConfirmRequest,
    ConfirmResult,
    FridgeHandoffItem,
    FridgeSendRequest,
    LineCreate,
    LineUpdate,
    PhotoReceiptCreate,
    ProductHistory,
    Receipt,
    ReceiptCreate,
    ReceiptSummary,
    ReceiptUpdate,
    ReceiptView,
    Recommendation,
    RecognizeRequest,
)
from .service import ReceiptConflict, ReceiptError, ReceiptNotFound, service

# 로그인한 사람의 냉장고로 한정 (화면 주소 /page는 page_or_login이 처리)
router = APIRouter(prefix="/api/receipt", tags=["receipt"], dependencies=[Depends(login_scope)])
STATIC_DIR = Path(__file__).parent / "static"
STATIC_FILES = {"receipt.js": "text/javascript", "receipt.css": "text/css"}
NO_CACHE = {"Cache-Control": "no-cache"}


class _ConfirmBody(ConfirmRequest):
    allow_same_contents: bool = False  # 직접 입력한 같은 내용 영수증을 일부러 한 번 더 기록할 때만 true


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ReceiptNotFound:
        raise HTTPException(status_code=404, detail="영수증(또는 줄)을 찾을 수 없어요.")
    except ReceiptError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except ReceiptConflict as error:
        raise HTTPException(status_code=409, detail=str(error))


@router.get("/status", summary="영수증 모듈 연결 확인")
def module_status() -> dict[str, str]:
    from .recognizer import get_recognizer

    return {"module": "receipt", "status": "ok", "recognizer": get_recognizer().name,
            "assistant": "llm" if llm.enabled() else "rule"}


# ---- 만들기 ----


@router.post("/recognize", response_model=ReceiptView, summary="영수증 사진 인식 (채팅 사진 첨부도 이 API)")
def recognize(data: RecognizeRequest, response: Response) -> ReceiptView:
    """사진을 저장하고 인식을 시도합니다. 인식 엔진이 없으면 status=recognition_failed로 돌려주고 직접 입력으로 이어갑니다.
    같은 사진은 새로 만들지 않고 기존 영수증을 돌려줍니다(200). 새로 만들면 201."""
    receipt, created = _call(service.recognize, data)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return service.view(receipt.id)


@router.post("/receipts", response_model=ReceiptView, status_code=status.HTTP_201_CREATED, summary="직접 입력·데모 입력")
def create(data: ReceiptCreate) -> ReceiptView:
    receipt = _call(service.create, data)
    return service.view(receipt.id)


@router.post("/receipts/from-photo", response_model=ReceiptView, status_code=status.HTTP_201_CREATED,
             summary="메인 사진 촬영·첨부 인식 결과로 확인 화면 만들기 (AI 켜져 있으면 상품 찾기 1회)")
def create_from_photo(data: PhotoReceiptCreate) -> ReceiptView:
    receipt = _call(service.create_from_photo, data)
    return service.view(receipt.id)


# ---- 조회 ----


@router.get("/receipts", response_model=list[ReceiptSummary], summary="영수증 목록 (최신순)")
def list_receipts() -> list[ReceiptSummary]:
    return service.summaries()


@router.get("/receipts/{receipt_id}", response_model=ReceiptView, summary="영수증 + 연결 후보 + 확정 전 확인할 것")
def get_receipt(receipt_id: int) -> ReceiptView:
    return _call(service.view, receipt_id)


@router.get("/receipts/{receipt_id}/image", summary="원본 사진")
def get_image(receipt_id: int) -> Response:
    data, content_type = _call(service.image, receipt_id)
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "private, max-age=3600"})


# ---- 인식 결과 수정 (확정 전) ----


@router.patch("/receipts/{receipt_id}", response_model=ReceiptView, summary="날짜·결제 총액·가계부 비식재료 포함 여부 수정")
def update_header(receipt_id: int, data: ReceiptUpdate) -> ReceiptView:
    _call(service.update_header, receipt_id, data)
    return service.view(receipt_id)


@router.post("/receipts/{receipt_id}/lines", response_model=ReceiptView, status_code=status.HTTP_201_CREATED, summary="줄 추가")
def add_line(receipt_id: int, data: LineCreate) -> ReceiptView:
    _call(service.add_line, receipt_id, data)
    return service.view(receipt_id)


@router.patch("/receipts/{receipt_id}/lines/{line_id}", response_model=ReceiptView, summary="줄 수정 (확정 후엔 냉장고 값만)")
def update_line(receipt_id: int, line_id: int, data: LineUpdate) -> ReceiptView:
    _call(service.update_line, receipt_id, line_id, data)
    return service.view(receipt_id)


@router.delete("/receipts/{receipt_id}/lines/{line_id}", response_model=ReceiptView, summary="줄 삭제 (확정 전)")
def delete_line(receipt_id: int, line_id: int) -> ReceiptView:
    _call(service.delete_line, receipt_id, line_id)
    return service.view(receipt_id)


@router.delete("/receipts/{receipt_id}", status_code=status.HTTP_204_NO_CONTENT, summary="확정 전 영수증 삭제")
def delete_receipt(receipt_id: int) -> Response:
    _call(service.delete, receipt_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- 확정 / 확정 후 ----


@router.post("/receipts/{receipt_id}/confirm", response_model=ConfirmResult, summary="확정: 구매 기록·가계부 반영")
def confirm(receipt_id: int, data: _ConfirmBody) -> ConfirmResult:
    """확인할 것이 남아 있으면 422. 같은 영수증을 이미 확정했으면 409(사진 같음) 또는 created=false(같은 영수증 재요청)."""
    return _call(service.confirm, receipt_id, data.request_id, data.allow_same_contents)


@router.post("/receipts/{receipt_id}/lines/{line_id}/unlink", response_model=ReceiptView, summary="장보기 연결 해제 (확정 후)")
def unlink(receipt_id: int, line_id: int) -> ReceiptView:
    _call(service.unlink, receipt_id, line_id)
    return service.view(receipt_id)


@router.post("/receipts/{receipt_id}/lines/{line_id}/exclude-fridge", response_model=ReceiptView, summary="냉장고 등록 제외")
def exclude_fridge(receipt_id: int, line_id: int) -> ReceiptView:
    _call(service.update_line, receipt_id, line_id, LineUpdate(to_fridge=False))
    return service.view(receipt_id)


@router.post("/receipts/{receipt_id}/fridge", response_model=ReceiptView, summary="냉장고에 넣기 (확정 후, 체크한 상품만)")
def send_fridge(receipt_id: int, data: FridgeSendRequest) -> ReceiptView:
    """체크한 상품만 냉장고로 넘기고(냉장고 연결 대기), 체크를 끈 상품은 냉장고 등록 제외. 구매 기록·가계부는 그대로."""
    _call(service.send_fridge, receipt_id, data.line_ids, data.expiry, data.ingredient_names)
    return service.view(receipt_id)


@router.post("/receipts/{receipt_id}/fridge/later", response_model=ReceiptView, summary="냉장고: 나중에 결정하기")
def fridge_later(receipt_id: int) -> ReceiptView:
    _call(service.fridge_later, receipt_id)
    return service.view(receipt_id)


@router.post("/receipts/{receipt_id}/cancel", response_model=ReceiptView, summary="구매 기록 취소 (영수증 전체)")
def cancel(receipt_id: int, data: CancelRequest) -> ReceiptView:
    if not data.confirm:
        raise HTTPException(status_code=422, detail="취소하려면 confirm=true로 한 번 더 확인해 주세요.")
    _call(service.cancel, receipt_id)
    return service.view(receipt_id)


@router.post("/receipts/{receipt_id}/correct", response_model=ReceiptView, summary="정정: 취소 후 같은 내용으로 새 확인 화면")
def correct(receipt_id: int, data: CancelRequest) -> ReceiptView:
    if not data.confirm:
        raise HTTPException(status_code=422, detail="정정하려면 confirm=true로 한 번 더 확인해 주세요.")
    draft = _call(service.correct, receipt_id)
    return service.view(draft.id)


@router.get("/receipts/{receipt_id}/fridge-handoff", response_model=list[FridgeHandoffItem], summary="냉장고로 넘길 품목 (연동 대기)")
def fridge_handoff(receipt_id: int) -> list[FridgeHandoffItem]:
    return _call(service.fridge_handoff, receipt_id)


# ---- 추천 데이터 ----


@router.get("/products", response_model=list[ProductHistory], summary="영수증으로 확인한 상품 이력")
def products() -> list[ProductHistory]:
    return service.product_history()


@router.get("/recommendations", response_model=list[Recommendation], summary="재구매 제안 (에이밀 기록 기준)")
def recommendations() -> list[Recommendation]:
    return service.recommendations()


# ---- 화면 ----


@router.get("/page", include_in_schema=False)
def page(request: Request):
    return page_or_login(request, lambda: FileResponse(STATIC_DIR / "receipt.html", media_type="text/html", headers=NO_CACHE))


@router.get("/page/{filename}", include_in_schema=False)
def page_asset(filename: str) -> FileResponse:
    if filename not in STATIC_FILES:
        raise HTTPException(status_code=404)
    return FileResponse(STATIC_DIR / filename, media_type=STATIC_FILES[filename], headers=NO_CACHE)
