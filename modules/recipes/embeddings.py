"""기존 레시피와 같은 OpenAI 모델·차원으로 검색 벡터 생성."""
from functools import lru_cache
import math
from .config import RecipeError, setting
from .http_client import post_json

DIMENSIONS = 384
RECIPE_VERSION = "recipes_ingredients_raw_v1"
FRIDGE_VERSION = "ingredient_names_sorted_v1"


def validate_vector(values) -> tuple[float, ...]:
    try:
        vector = tuple(float(value) for value in values)
        if len(vector) != DIMENSIONS or not all(math.isfinite(v) for v in vector) or not any(vector):
            raise ValueError("invalid vector")
        return vector
    except (TypeError, ValueError, OverflowError):
        raise RecipeError("임베딩 벡터의 차원 또는 값이 올바르지 않아요.") from None


def vector_literal(values) -> str:
    return "[" + ",".join(str(v) for v in validate_vector(values)) + "]"


@lru_cache(maxsize=256)
def _embed_cached(text: str, model: str) -> tuple[float, ...]:
    key = setting("OPENAI_API_KEY")
    if not key:
        raise RecipeError("기존 레시피 벡터와 비교하려면 OPENAI_API_KEY가 필요해요.")
    result = post_json("https://api.openai.com/v1/embeddings", key,
                       {"model": model, "input": text, "dimensions": DIMENSIONS}, "검색 임베딩")
    try:
        return validate_vector(result["data"][0]["embedding"])
    except (KeyError, IndexError, TypeError):
        raise RecipeError("검색 임베딩을 생성하지 못했어요.") from None


def embed(text: str, model: str) -> tuple[float, ...]:
    if model not in {"text-embedding-3-small", "text-embedding-3-large"}:
        raise RecipeError("기존 벡터의 OpenAI 임베딩 모델 설정을 확인해 주세요.")
    if not text.strip():
        raise RecipeError("추천받을 재료를 입력해 주세요.", 422)
    return _embed_cached(text, model)
