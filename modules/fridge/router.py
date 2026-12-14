"""냉장고 식재료의 등록·수량·소비기한과 식료품별 메모를 관리합니다.

로그인한 사람의 냉장고 재고를 다룹니다 (shared.login_scope). 저장은 store.py:
DB가 있으면 Supabase 팀 재료 기록, 없으면 서버 메모리.
"""
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, Depends, Header, HTTPException, status

from shared.login_scope import login_scope
from shared.database import enabled

from .schemas import FridgeItem, FridgeItemCreate, FridgeItemUpdate, FridgeMemo, FridgeMemoWrite, StockQuantity, StockRemoval, BatchStockRemoval
from .service import plan_consumption
from .store import store, today_kst
from .web import router as page_router
from .registration import register

RegistrationKey = Annotated[str | None, Header(alias='Idempotency-Key',min_length=8,max_length=120,pattern=r'^[A-Za-z0-9._:-]+$')]

api_router = APIRouter(prefix="/api/fridge", tags=["fridge"], dependencies=[Depends(login_scope)])


def get_item(item_id: UUID) -> FridgeItem:
    item = store().get(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="식재료를 찾을 수 없습니다.")
    return item


def get_memo_index(item: FridgeItem, memo_id: UUID) -> int:
    for index, memo in enumerate(item.memos):
        if memo.id == memo_id:
            return index
    raise HTTPException(status_code=404, detail="메모를 찾을 수 없습니다.")


@api_router.get("/status", summary="내 냉장고 모듈 연결 확인")
def module_status() -> dict[str, str]:
    """냉장고 라우터의 연결 상태를 반환합니다."""
    return {"module": "fridge", "status": "ok"}


@api_router.get("/items", summary="식재료 목록 조회")
def list_items() -> list[FridgeItem]:
    from modules.agent.entrypoints import inventory_request
    return inventory_request(lambda:store().all())


@api_router.post("/items", status_code=status.HTTP_201_CREATED, summary="식재료 등록")
def create_item(payload: FridgeItemCreate, idempotency_key: RegistrationKey = None) -> FridgeItem:
    return register(store(),[payload],idempotency_key,single=True)


@api_router.get('/items/cook-candidates',summary='레시피 표준 재료 ID에 포함된 조리 재고 후보')
def cook_candidates(recipe_id: UUID) -> list[FridgeItem]:
    if not enabled():raise HTTPException(503,'조리 재료의 표준 ID를 확인할 DB 연결이 필요합니다.')
    return store().cook_candidates(recipe_id)


@api_router.post("/items/batch", status_code=status.HTTP_201_CREATED, summary="식재료 일괄 등록")
def create_items(payload: Annotated[list[FridgeItemCreate], Body(min_length=1)], idempotency_key: RegistrationKey = None) -> list[FridgeItem]:
    return register(store(),payload,idempotency_key)


@api_router.post("/items/batch-delete", status_code=status.HTTP_204_NO_CONTENT, summary="식재료 일괄 삭제")
def delete_items(payload: BatchStockRemoval) -> None:
    store().remove_with_reason(payload.item_ids, None, payload.reason, payload.request_id)


@api_router.patch("/items/{item_id}", summary="식재료 이름·수량·소비기한 수정")
def update_item(item_id: UUID, payload: FridgeItemUpdate) -> FridgeItem:
    return store().update(item_id, payload)


@api_router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT, summary="식재료 삭제")
def delete_item(item_id: UUID, payload: StockRemoval) -> None:
    if payload.amount is not None:
        raise HTTPException(422, '부분 삭제는 수량 삭제 API를 사용해 주세요.')
    store().remove_with_reason([item_id], None, payload.reason, payload.request_id)


@api_router.post("/items/consume", summary="요리에 사용한 식재료 일괄 차감")
def consume_items(
    payload: Annotated[list[StockQuantity], Body(min_length=1)],
    recipe_id: UUID | None = None,
    request_id: UUID | None = None,
) -> list[FridgeItem]:
    if recipe_id is not None:
        if request_id is None:
            raise HTTPException(status_code=422, detail="조리 완료 요청 ID가 필요합니다.")
        if not enabled():raise HTTPException(503,'조리 재료의 표준 ID를 확인할 DB 연결이 필요합니다.')
        return store().consume_recipe(payload, recipe_id, request_id)
    items = {item.id: item for item in store().all()}
    changes = plan_consumption(items, payload, today_kst())
    if changes is None:
        raise HTTPException(status_code=409, detail="요리에 필요한 식재료의 수량이 부족합니다.")
    for item_id, remaining in changes.items():
        store().set_amount(item_id, remaining)
    return store().all()


@api_router.post("/items/{item_id}/remove", summary="식재료 수량 삭제")
def remove_quantity(item_id: UUID, payload: StockRemoval) -> FridgeItem | None:
    items = store().remove_with_reason([item_id], payload.amount, payload.reason, payload.request_id)
    return next((item for item in items if item.id == item_id), None)


@api_router.post("/items/{item_id}/memos", status_code=status.HTTP_201_CREATED, summary="메모 추가")
def create_memo(item_id: UUID, payload: FridgeMemoWrite) -> FridgeMemo:
    item = get_item(item_id)
    memos = store().set_memos(item_id, [*item.memos, FridgeMemo(id=uuid4(), text=payload.text)])
    return memos[-1]


@api_router.patch("/items/{item_id}/memos/{memo_id}", summary="메모 수정")
def update_memo(item_id: UUID, memo_id: UUID, payload: FridgeMemoWrite) -> FridgeMemo:
    item = get_item(item_id)
    index = get_memo_index(item, memo_id)
    memos = list(item.memos)
    memos[index] = FridgeMemo(id=memo_id, text=payload.text)
    return store().set_memos(item_id, memos)[index]


@api_router.delete("/items/{item_id}/memos/{memo_id}", status_code=status.HTTP_204_NO_CONTENT, summary="메모 삭제")
def delete_memo(item_id: UUID, memo_id: UUID) -> None:
    item = get_item(item_id)
    index = get_memo_index(item, memo_id)
    store().set_memos(item_id, [m for i, m in enumerate(item.memos) if i != index])


router = APIRouter()
router.include_router(api_router)
router.include_router(page_router)
