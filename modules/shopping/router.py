"""사이트별 장보기 목록, 구매 기록, 대화 입력.

화면: S-18 장보기, S-45 장보기 추가 완료, S-46 장보기 완료 체크
확인용 화면: GET /api/shopping/page
"""
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Response, status, Depends, Request

from shared.login_scope import login_scope, page_or_login
from fastapi.responses import FileResponse

from modules.budget.schemas import Expense
from modules.budget.service import ExpenseNotFound

from shared import llm

from .chat import ChatTokenConflict, ChatTokenNotFound, chat
from modules.budget.schemas import MONTH_PATTERN
from modules.budget.service import current_month

from .schemas import (
    AddItemResult,
    AutoAddRequest,
    AutoAddResult,
    AutoRules,
    ChatRequest,
    ChatResponse,
    ConfirmRequest,
    ConfirmResult,
    DeleteResult,
    ExclusionCreate,
    ItemStatus,
    LegacyImport,
    LegacyImportResult,
    PurchaseCreate,
    ShoppingItem,
    ShoppingItemCreate,
    ShoppingItemList,
    ShoppingItemUpdate,
    PurchaseHistory,
    RecommendationList,
)
from .service import ShoppingError, ShoppingItemNotFound, service

# 로그인한 사람의 냉장고로 한정 (화면 주소 /page는 page_or_login이 처리)
router = APIRouter(prefix="/api/shopping", tags=["shopping"], dependencies=[Depends(login_scope)])
STATIC_DIR = Path(__file__).parent / "static"
NO_CACHE = {"Cache-Control": "no-cache"}  # 화면 파일을 고치면 바로 반영되도록
STATIC_FILES = {
    "shopping.js": "text/javascript",
    "shopping.css": "text/css",
    "PretendardVariable.woff2": "font/woff2",
    "aimeal_logo.svg": "image/svg+xml",  # 데모 로고 복사본 (팀 공용 위치가 생기면 교체)
    "aimeal_logo_dark.svg": "image/svg+xml",
}


def _not_found(item_id: int) -> HTTPException:
    return HTTPException(status_code=404, detail=f"장보기 항목 {item_id}을(를) 찾을 수 없습니다.")


def _bad_request(error: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(error))


@router.get("/status", summary="장보기 모듈 연결 확인")
def module_status() -> dict[str, str]:
    return {"module": "shopping", "status": "ok", "assistant": "llm" if llm.enabled() else "rule"}


# ---- 장보기 항목 ----


@router.get("/items", response_model=ShoppingItemList, summary="장보기 목록 조회")
def list_items(
    status_filter: ItemStatus = Query(ItemStatus.all, alias="status"),
) -> ShoppingItemList:
    return service.list_items(status_filter)


@router.post(
    "/items",
    response_model=AddItemResult,
    status_code=status.HTTP_201_CREATED,
    summary="장보기 항목 추가",
    responses={200: {"description": "같은 이름의 미완료 항목이 있어 추가하지 않음"}},
)
def add_item(data: ShoppingItemCreate, response: Response) -> AddItemResult:
    """planned_qty를 비우면 '양파 1개'처럼 이름 끝 수량을 씁니다. 사이트를 비우면 '미지정'입니다(레시피 담기)."""
    try:
        item, created = service.add_item(data)
    except ShoppingError as error:
        raise _bad_request(error)
    if not created:
        response.status_code = status.HTTP_200_OK
    return AddItemResult(item=item, created=created)


@router.delete("/items", response_model=DeleteResult, summary="구매 완료 항목 일괄 삭제")
def clear_done() -> DeleteResult:
    return DeleteResult(deleted=service.clear_done())


@router.get("/items/{item_id}", response_model=ShoppingItem, summary="장보기 항목 조회")
def get_item(item_id: int) -> ShoppingItem:
    try:
        return service.get_item(item_id)
    except ShoppingItemNotFound:
        raise _not_found(item_id)


@router.patch("/items/{item_id}", response_model=ShoppingItem, summary="장보기 항목 수정")
def update_item(item_id: int, data: ShoppingItemUpdate) -> ShoppingItem:
    """이름·사이트·계획 수량·단위·장바구니 확인 수량·링크·메모. 장바구니 수량은 '그 값으로' 저장합니다."""
    try:
        return service.update_item(item_id, data)
    except ShoppingItemNotFound:
        raise _not_found(item_id)


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT, summary="장보기 항목 삭제")
def delete_item(item_id: int) -> Response:
    """항목만 지웁니다. 이미 기록한 구매(가계부 거래)는 남습니다."""
    try:
        service.delete_item(item_id)
    except ShoppingItemNotFound:
        raise _not_found(item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- 구매 기록 ----


@router.post(
    "/items/{item_id}/purchases",
    response_model=Expense,
    status_code=status.HTTP_201_CREATED,
    summary="구매 완료 기록",
    responses={200: {"description": "같은 request_id로 이미 기록됨 (중복 기록 안 함)"}},
)
def record_purchase(item_id: int, data: PurchaseCreate, response: Response) -> Expense:
    """구매 완료 수량을 늘리고 가계부 거래를 만듭니다. amount가 없으면 '금액 미입력'으로 남습니다."""
    try:
        expense, _, created = service.record_purchase(
            item_id, data.quantity, data.amount, data.purchased_on, data.request_id
        )
    except ShoppingItemNotFound:
        raise _not_found(item_id)
    except ShoppingError as error:
        raise _bad_request(error)
    if not created:
        response.status_code = status.HTTP_200_OK
    return expense


@router.get("/purchases", response_model=PurchaseHistory, summary="구매 기록 (에이밀에 기록한 구매)")
def purchase_history(
    month: str | None = Query(None, pattern=MONTH_PATTERN, description="YYYY-MM. 비우면 이번 달"),
) -> PurchaseHistory:
    """쇼핑몰 주문 내역이 아니라 사용자가 에이밀에 구매 완료로 기록한 내용입니다. 취소한 기록은 빠집니다."""
    return service.purchase_history(month or current_month())


@router.get("/recommendations", response_model=RecommendationList, summary="AI 추천 (구매 기록 + 냉장고 재고)")
def recommendations() -> RecommendationList:
    """최근 3개월 구매 기록 중 냉장고에 없거나 조금 남았거나 소비기한이 임박한 재료를 추천합니다. LLM을 부르지 않습니다."""
    return service.recommend()


@router.post("/purchases/{expense_id}/cancel", response_model=Expense, summary="구매 기록 취소")
def cancel_purchase(expense_id: int) -> Expense:
    """가계부 거래를 취소하고 구매 완료 수량을 되돌립니다. 두 번 눌러도 한 번만 되돌립니다."""
    try:
        expense, _ = service.cancel_purchase(expense_id)
    except ExpenseNotFound:
        raise HTTPException(status_code=404, detail="구매 기록을 찾을 수 없습니다.")
    except ShoppingError as error:
        raise _bad_request(error)
    return expense


# ---- 대화 ----


@router.post("/chat", response_model=ChatResponse, summary="대화로 장보기 기록·조회 (LLM, 못 쓰면 규칙 기반)")
def chat_message(data: ChatRequest) -> ChatResponse:
    """문장을 해석해 조회하거나 기록합니다. 구매 완료·삭제와 LLM이 해석한 변경은 바로 저장하지 않고 확인 토큰을 돌려줍니다."""
    return chat.handle(data.text, data.item_id, data.request_id, data.history)


@router.post("/chat/confirm", response_model=ConfirmResult, summary="대화 요청 확인 (저장)")
def chat_confirm(data: ConfirmRequest) -> ConfirmResult:
    try:
        return chat.confirm(data.token)
    except ChatTokenNotFound:
        raise HTTPException(status_code=404, detail="확인할 요청을 찾을 수 없어요.")
    except ChatTokenConflict as error:
        raise HTTPException(status_code=409, detail=str(error))


@router.post("/chat/cancel", response_model=ConfirmResult, summary="대화 요청 취소")
def chat_cancel(data: ConfirmRequest) -> ConfirmResult:
    try:
        return chat.cancel(data.token)
    except ChatTokenNotFound:
        raise HTTPException(status_code=404, detail="취소할 요청을 찾을 수 없어요.")
    except ChatTokenConflict as error:
        raise HTTPException(status_code=409, detail=str(error))


# ---- 이전 데이터 변환 ----


@router.post("/migrate/legacy", response_model=LegacyImportResult, summary="이전 {name, checked} 장보기 데이터 가져오기")
def import_legacy(data: LegacyImport) -> LegacyImportResult:
    return service.import_legacy(data.import_id, data.items)


# ---- 룰 베이스 자동 추가 ----


@router.get("/auto/rules", response_model=AutoRules, summary="자동 추가 규칙 조회")
def auto_rules() -> AutoRules:
    return service.rules()


@router.post("/auto/run", response_model=AutoAddResult, summary="냉장고 상태로 자동 추가 실행")
def auto_run(data: AutoAddRequest) -> AutoAddResult:
    return service.auto_add(data.fridge_items)


@router.get("/auto/exclusions", response_model=list[str], summary="자동 추가 제외 목록")
def list_exclusions() -> list[str]:
    return service.rules().excluded_items


@router.post("/auto/exclusions", response_model=list[str], status_code=status.HTTP_201_CREATED, summary="자동 추가 제외 등록")
def add_exclusion(data: ExclusionCreate) -> list[str]:
    return service.exclude(data.name)


@router.delete("/auto/exclusions/{name}", status_code=status.HTTP_204_NO_CONTENT, summary="자동 추가 제외 해제")
def remove_exclusion(name: str) -> Response:
    if not service.unexclude(name):
        raise HTTPException(status_code=404, detail=f"제외 목록에 '{name}'이(가) 없습니다.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- 확인용 화면 ----


@router.get("/page", include_in_schema=False)
def page(request: Request):
    return page_or_login(request, lambda: FileResponse(STATIC_DIR / "shopping.html", media_type="text/html", headers=NO_CACHE))


@router.get("/page/{filename}", include_in_schema=False)
def page_asset(filename: str) -> FileResponse:
    if filename not in STATIC_FILES:  # 정해진 파일만 제공 (경로 조작 방지)
        raise HTTPException(status_code=404)
    return FileResponse(STATIC_DIR / filename, media_type=STATIC_FILES[filename], headers=NO_CACHE)
