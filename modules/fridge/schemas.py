"""냉장고 식재료 API의 요청과 응답 모델."""

from datetime import date
from typing import Literal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

IngredientName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class StockQuantity(BaseModel):
    name: IngredientName
    amount: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class FridgeItemCreate(StockQuantity):
    ingredient_name: IngredientName | None = None
    expires_on: date | None = None
    group: Literal["produce", "meat", "seafood", "dairy", "pantry", "other"] | None = None
    storage_method: Literal["frozen", "refrigerated", "room_temperature"] = "refrigerated"


class FridgeMemoWrite(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class FridgeMemo(FridgeMemoWrite):
    id: UUID
    text: Annotated[str, Field(min_length=1, max_length=500)]


class FridgeItem(FridgeItemCreate):
    id: UUID
    amount: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    memos: list[FridgeMemo] = Field(default_factory=list)


class FridgeItemUpdate(BaseModel):
    amount: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    expires_on: date | None
    name: IngredientName | None = None
    storage_method: Literal["frozen", "refrigerated", "room_temperature"] | None = None
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)] | None = None


class StockRemoval(BaseModel):
    amount: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None
    reason: Literal['use', 'discard', 'correction']
    request_id: UUID


class BatchStockRemoval(BaseModel):
    item_ids: Annotated[list[UUID], Field(min_length=1, max_length=200)]
    reason: Literal['use', 'discard', 'correction']
    request_id: UUID
