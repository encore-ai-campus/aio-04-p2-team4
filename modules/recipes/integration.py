"""Home and recipe screens share the same authenticated SQL coverage search."""
import re
from shared.home_activity.common import Problem
from .config import COVERAGE_RECOMMENDATION_LIMIT, RecipeError
from .matching import NOTICE, EMPTY_MESSAGE
from .repository import RecipeRepository
from .schemas import RecommendationRequest
from .service import recommend


def is_recipe_question(query: str) -> bool:
    if re.search(r"추가해|등록해|샀어|샀어요|삭제해|버렸|먹었|수정해|다\s*썼",query):
        return False
    return bool(re.search(r"레시피|뭐.*(?:먹|만들|해먹)|요리.*(?:추천|알려|찾)|메뉴.*추천|냉장고.*추천|(?:으로|로).*(?:만들어\s*(?:줘|주세요)|해\s*먹)",query))


def home_card(row: dict) -> dict:
    rid = str(row["recipe_id"])
    return {"id":rid, "recipe_id":rid, "name":row["title"], "title":row["title"],
            "ingredients":row.get("ingredients_raw") or "", "time":None,
            "cover_small_source_url":row.get("cover_small_source_url"),
            "detail_url":"/api/recipes/page/detail/"+rid,
            **{key:row[key] for key in ("owned_count","total_count","coverage_percent",
                                       "missing_ingredients","unrecognized_inputs")}}


def home_recipe_provider(db, fridge_id: str, user_id: str, query: str = "", *, include_metadata=False):
    if not fridge_id or query and not is_recipe_question(query):
        return []
    try:
        result = recommend(RecommendationRequest(fridge_id=fridge_id,text=query),
                           user_id, RecipeRepository(db.connection))
        cards = [home_card(row) for row in result["recipes"]]
        return dict(result, recipeCards=cards) if include_metadata else cards
    except RecipeError as error:
        if not query:
            return []
        raise Problem(error.status,error.message,"RECIPE_UNAVAILABLE") from None


def recipe_answer(result) -> dict:
    metadata = result if isinstance(result, dict) else {}
    cards = metadata.get("recipeCards", []) if isinstance(result, dict) else result
    chosen = cards[:COVERAGE_RECOMMENDATION_LIMIT]
    text = (metadata.get("message") or metadata.get("fallback_notice") or "재료 종류 보유율이 75% 이상인 레시피예요.") if chosen else metadata.get('message',EMPTY_MESSAGE)
    if chosen and metadata.get('fallback_used') and metadata.get('minimum_coverage_percent') == 40 and not metadata.get('ingredient_only_used'):
        text = "만들어보세요!🍆🥕🥔🫛🫑(보유율 40%이상인 레시피들로 추천해요😊)"
    elif chosen and metadata.get('minimum_coverage_percent', 75) == 75 and not metadata.get('ingredient_only_used'):
        text = "만들어보세요!🍆🥕🥔🫛🫑(보유율 75%이상인 레시피들로 추천해요😊)"
    return {"text":text, "matches":[r["id"] for r in chosen], "recipeCards":chosen,
            "engine":"recipe-ingredients", "unrecognized_inputs":metadata.get("unrecognized_inputs", []),
            **{key:metadata[key] for key in ("primary_match_count","fallback_used","minimum_coverage_percent","fallback_notice",
                "recommendation_mode","requested_ingredients","requested_inputs","ingredient_only_used","needs_clarification") if key in metadata},
            "notice":" ".join([metadata.get('notice',NOTICE), *metadata.get("warnings", [])])}


def install_recipe_integration(app):
    app.state.home_recipe_provider = home_recipe_provider
