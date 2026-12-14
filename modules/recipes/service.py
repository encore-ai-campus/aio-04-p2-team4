"""Selected authorized fridge -> standard ingredient IDs -> SQL coverage ranking."""
from .config import RecipeError
from .matching import (NOTICE, FALLBACK_NOTICE, EMPTY_MESSAGE, REQUESTED_NOTICE,
    INGREDIENT_ONLY_NOTICE, REQUESTED_FALLBACK_NOTICE, REQUESTED_EMPTY_MESSAGE)
from . import intent
from .repository import RecipeRepository
from .schemas import RecommendationRequest
from .profile_preferences import recommendation_preferences, assert_required_allowed


def recommend(data: RecommendationRequest, user_id: str | None = None, repository=None) -> dict:
    if not user_id:
        raise RecipeError("냉장고로 추천받으려면 먼저 로그인해 주세요.", 401)
    if data.require_all_ingredients or data.minimum_similarity:
        raise RecipeError("추천 조건이 변경됐어요. 냉장고 재료 종류 보유율 기준으로 다시 요청해 주세요.", 422)
    repo = repository if repository is not None else RecipeRepository()
    fridge_id = str(data.fridge_id) if data.fridge_id else None
    if not fridge_id:
        fridges = repo.fridges(user_id)
        if not fridges:
            raise RecipeError("연결된 냉장고가 없어요. 냉장고를 먼저 등록해 주세요.", 404)
        if len(fridges) != 1:
            raise RecipeError("추천에 사용할 냉장고를 선택해 주세요.", 409)
        fridge_id = str(fridges[0]["id"])
    exclusions = []
    requested_diet = None
    if data.text.strip() and not intent.is_generic_fridge_request(data.text):
        # Preserve the membership boundary before any LLM request; search checks it
        # again so a membership revoked during parsing cannot expose recipe inputs.
        repo.ensure_fridge_access(fridge_id,user_id)
        profile_rows = repo.profile_context(fridge_id,user_id)
        parsed = intent.interpret(data.text, profile_rows=profile_rows)
        requested = list(dict.fromkeys(name.strip() for name in parsed.required_ingredients if name.strip()))
        exclusions = parsed.excluded_ingredients
        requested_diet = parsed.requested_diet
        rules = recommendation_preferences(profile_rows,exclusions,requested_diet)
        assert_required_allowed(requested,rules)
        if requested:
            return recommend_requested(repo,fridge_id,user_id,requested,data.limit,exclusions=exclusions,requested_diet=requested_diet)
    conditions = {}
    if exclusions: conditions["exclusions"] = exclusions
    if requested_diet: conditions["requested_diet"] = requested_diet
    result = repo.recommend_by_ingredients(fridge_id, user_id, data.limit, **conditions)
    unknown = result["unrecognized_inputs"]
    rows = [dict(row, unrecognized_inputs=unknown) for row in result["recipes"]]
    fallback_notice = FALLBACK_NOTICE if result["fallback_used"] and rows else ""
    return {
        "mode":"fridge", "fridge_id":fridge_id,
        "search_text":", ".join(result["input_names"]), "ingredients":result["input_names"],
        "recipes":rows, "count":len(rows), "unrecognized_inputs":unknown,
        "notice":NOTICE, "warnings":[], "source_stale":False,
        "primary_match_count":result["primary_match_count"],
        "fallback_used":result["fallback_used"],
        "minimum_coverage_percent":result["minimum_coverage_percent"],
        "applied_diet":result.get("applied_diet"),
        "fallback_notice":fallback_notice,
        "ingredients_version":result["ingredients_version"],
        "embedded_ingredients_version":result["embedded_ingredients_version"],
        "message":(fallback_notice or "재료 종류 보유율이 75% 이상인 레시피예요.") if rows else
            "식단·알레르기·제외 재료 조건에 맞는 레시피가 없어요. 조건은 유지한 채 다른 재료로 검색해 주세요." if result.get("has_restrictions") else EMPTY_MESSAGE,
    }


def recommend_requested(repo, fridge_id: str, user_id: str, names: list[str], limit: int, *, exclusions=(), requested_diet=None) -> dict:
    conditions = {}
    if exclusions: conditions["exclusions"] = exclusions
    if requested_diet: conditions["requested_diet"] = requested_diet
    result = repo.recommend_with_requested_ingredients(fridge_id,user_id,names,limit,**conditions)
    unrecognized=result['unrecognized_requested_inputs']
    ambiguous=result['ambiguous_requested_inputs']
    unknown=sorted(set(result['unrecognized_inputs']) | set(unrecognized))
    rows=[dict(row,unrecognized_inputs=unknown) for row in result['recipes']]
    ingredient_only=result['ingredient_only_used']
    fallback_notice=(REQUESTED_FALLBACK_NOTICE if ingredient_only else FALLBACK_NOTICE) if result['fallback_used'] and rows else ''
    mode='requested_ingredient_only' if ingredient_only else 'requested_coverage'
    message=(fallback_notice or '요청하신 재료를 모두 포함하고 재료 종류 보유율이 75% 이상인 레시피예요.') if rows else REQUESTED_EMPTY_MESSAGE
    if unrecognized or ambiguous:
        # No partial-name search and no ingredient-only fallback for unknown names.
        rows=[]; mode='clarification'; fallback_notice=''
        parts=[]
        if unrecognized:
            parts.append('재료 사전에서 찾지 못한 재료: '+', '.join(unrecognized))
        if ambiguous:
            parts.append('여러 표준 재료에 연결된 이름: '+', '.join(ambiguous))
        message=' / '.join(parts)+'. 사용할 재료명을 확인해 다시 입력해 주세요.'
    conflicts = result.get('conflicting_requested_inputs', [])
    if conflicts:
        rows=[]; mode='clarification'; fallback_notice=''
        message='필수 재료가 식단·알레르기·제외 조건과 충돌해요: '+', '.join(conflicts)+'. 조건을 확인해 주세요.'
    response={
        'mode':'fridge','recommendation_mode':mode,'fridge_id':fridge_id,
        'search_text':', '.join(result['input_names']),'ingredients':result['input_names'],
        'requested_inputs':names,'requested_ingredients':result['requested_ingredients'],
        'requested_ingredient_ids':result['requested_ingredient_ids'],
        'unrecognized_requested_inputs':unrecognized,'ambiguous_requested_inputs':ambiguous,
        'recipes':rows,'count':len(rows),'unrecognized_inputs':unknown,
        'notice':INGREDIENT_ONLY_NOTICE if ingredient_only and rows else REQUESTED_NOTICE,
        'warnings':[],'source_stale':False,'primary_match_count':result['primary_match_count'],
        'coverage_match_count':result['coverage_match_count'],
        'fallback_used':bool(result['fallback_used'] and rows),
        'ingredient_only_used':bool(ingredient_only and rows),
        'minimum_coverage_percent':result['minimum_coverage_percent'],
        'fallback_notice':fallback_notice,'needs_clarification':bool(unrecognized or ambiguous or conflicts),
        'applied_diet':result.get('applied_diet'),
        'ingredients_version':result['ingredients_version'],
        'embedded_ingredients_version':result['embedded_ingredients_version'],'message':message}
    if not response['needs_clarification']:
        response['message']=intent.result_guidance(response)
    return response
