"""입력과 OpenAI 응답 검증."""
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field
from .config import COVERAGE_RECOMMENDATION_LIMIT

Diet = Literal["일반 식단", "한식", "일식", "중식", "고단백 식단", "저탄수 식단",
               "저염 식단", "간편 식단", "비건 식단", "유제품·달걀 허용 채식", "채소 중심 식단"]


class RecommendationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(default="", max_length=1500)
    mode: Literal["auto", "text", "fridge"] = "auto"
    fridge_id: UUID | None = None
    limit: int = Field(default=COVERAGE_RECOMMENDATION_LIMIT, ge=1, le=COVERAGE_RECOMMENDATION_LIMIT)
    minimum_similarity: float = Field(default=0.0, ge=-1.0, le=1.0, description="Legacy field; only zero is supported")
    require_all_ingredients: bool = Field(default=False, description="Legacy field; only false is supported")


class InterpretedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search_text: str = Field(max_length=1000)
    ingredients: list[str] = Field(max_length=30)
    required_ingredients: list[str] = Field(default_factory=list, max_length=30)
    needs_clarification: bool = False
    excluded_ingredients: list[str] = Field(max_length=30)
    use_fridge: bool
    requested_diet: Diet | None = None
