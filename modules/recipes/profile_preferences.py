"""Translate saved profile preferences into inputs for recipe matching."""

import re
from .config import RecipeError

_ALLERGEN_VARIANTS = (
    ("달걀", "계란", "난류", "난백", "난황", "egg"),
    ("우유", "유제품", "유청", "분유", "버터", "치즈", "요거트", "milk"),
    ("땅콩", "피넛", "peanut"),
    ("밀", "밀가루", "wheat"),
    ("대두", "두부", "soy"),
    ("새우", "shrimp"), ("게", "꽃게", "crab"),
    ("호두", "walnut"), ("잣", "pine_nut"),
)
_ALIASES = {name.casefold(): names for names in _ALLERGEN_VARIANTS for name in names}
_DIET_NUTRIENTS = {
    "저염 식단": ("sodium_mg", 1),
    "고단백 식단": ("protein_g", -1),
    "저탄수 식단": ("carbohydrate_g", 1),
}
_DIET_KEYWORDS = {
    "한식": r"한식|김치|된장|고추장|비빔밥|국밥",
    "일식": r"일식|우동|메밀소바|가쓰오|돈부리|미소",
    "중식": r"중식|마라|짜장|짬뽕|굴소스|탕수",
    "간편 식단": r"간편|간단|전자레인지|원팬",
    "채소 중심 식단": r"채소|샐러드|나물|브로콜리|양배추|가지|단호박|버섯",
}
_MEAT = (
    "고기", "육류", "소", "돼지", "닭", "오리", "양", "생닭", "통닭", "소고기", "쇠고기", "돼지고기", "닭고기", "오리고기", "양고기", "칠면조",
    "삼겹살", "차돌박이", "우삼겹", "항정살", "다짐육", "다진고기", "간고기", "돈육", "우육", "계육",
    "닭가슴살", "닭안심", "닭다리", "닭날개", "닭정육", "훈제오리", "오리훈제", "소갈비", "돼지갈비",
    "소등심", "소안심", "돼지등심", "돼지안심", "돼지목살", "햄", "베이컨", "소시지", "소세지", "스팸",
    "라드", "사골", "우골", "돈골", "치킨스톡", "치킨스톡큐브", "닭육수", "소고기육수", "쇠고기육수", "beef", "pork", "chicken", "duck", "lamb",
)
_SEAFOOD = (
    "생선", "해산물", "수산물", "어패류", "멸치", "새우", "오징어", "문어", "낙지", "주꾸미", "쭈꾸미",
    "게", "게살", "꽃게", "대게", "가재", "조개", "바지락", "모시조개", "홍합", "전복", "소라", "꼬막",
    "굴", "굴살", "생굴", "가리비", "관자", "고등어", "연어", "참치", "명태", "황태", "북어", "대구",
    "동태", "갈치", "가자미", "광어", "우럭", "조기", "꽁치", "삼치", "장어", "아귀", "정어리",
    "어묵", "맛살", "게맛살", "새우젓", "젓갈", "액젓", "굴소스", "피시소스", "어간장", "가쓰오", "가츠오",
    "가다랑어", "명란", "날치알", "어란", "멸치육수", "해물육수",
)
_DAIRY = ("우유", "유제품", "유청", "분유", "탈지분유", "전지분유", "버터", "치즈", "요거트", "요구르트", "생크림", "연유", "탈지유", "카제인", "milk", "whey", "cheese", "butter", "cream", "casein", "yogurt")
_EGGS = ("달걀", "계란", "난류", "난백", "난황", "전란", "난액", "egg")
_GROUPS = {
    "고기": _MEAT, "육류": _MEAT, "해산물": _SEAFOOD, "생선": _SEAFOOD,
    "유제품": _DAIRY, "우유": _DAIRY, "달걀": _EGGS, "계란": _EGGS,
    "고수": ("고수", "코리앤더", "실란트로", "coriander", "cilantro"),
}
_GROUPS.update({name.casefold(): _DAIRY for name in _DAIRY})
_GROUPS.update({name.casefold(): _EGGS for name in _EGGS})
_HARD_DIETS = {
    "비건 식단": (*_MEAT, *_SEAFOOD, *_DAIRY, *_EGGS, "꿀", "벌꿀", "honey", "젤라틴", "gelatin"),
    "유제품·달걀 허용 채식": (*_MEAT, *_SEAFOOD, "젤라틴", "gelatin"),
}


def _names(value):
    return [name.strip() for name in re.split(r"[,;·\r\n]+", value or "") if name.strip()]


def _expand(names):
    result = []
    for name in names:
        result.extend(_GROUPS.get(name.casefold(), _ALIASES.get(name.casefold(), (name,))))
    return list(dict.fromkeys(result))


def prompt_context(rows):
    """식사 조건만 LLM에 전달합니다. 이름·이메일·사용자 ID는 포함하지 않습니다."""
    return {
        "saved_diet": next((row["diet"] for row in rows if row["is_self"]), None) or "일반 식단",
        "allergies": _expand([name for row in rows if row["allergy_status"] == "yes" for name in _names(row["allergy"])]),
        "excluded_ingredients": _expand([name for row in rows for name in _names(row["excluded_ingredients"])]),
    }


def assert_required_allowed(names, rules):
    excluded = {re.sub(r"\s+", "", name).casefold() for name in rules["exclusions"]}
    conflicts = [name for name in names if any(
        ban == re.sub(r"\s+", "", name).casefold() or
        len(ban) > 1 and ban in re.sub(r"\s+", "", name).casefold() for ban in excluded)]
    if conflicts:
        raise RecipeError("필수 재료가 식단·알레르기·제외 조건과 충돌해요: " + ", ".join(conflicts) + ". 조건을 확인해 주세요.", 422)


def recommendation_preferences(rows, requested_exclusions=(), requested_diet=None):
    diet = next((row["diet"] for row in rows if row["is_self"]), None)
    exclusions = []
    for row in rows:
        for value in (row["allergy"] if row["allergy_status"] == "yes" else None,
                      row["excluded_ingredients"]):
            if value:
                for entry in re.split(r"[,;·\r\n]+", value):
                    name = entry.strip()
                    if name:
                        exclusions.extend(_expand([name]))
    for entry in requested_exclusions:
        name = entry.strip()
        if name:
            exclusions.extend(_expand([name]))
    # 저장된 비건/채식 제한은 요청으로 느슨하게 만들지 않습니다.
    if diet in _HARD_DIETS and (requested_diet == "일반 식단" or
            diet == "비건 식단" and requested_diet == "유제품·달걀 허용 채식"):
        raise RecipeError("요청한 식단이 저장된 채식 설정과 충돌해요. 식단 설정 또는 요청을 확인해 주세요.", 422)
    hard_diets = {value for value in (diet, requested_diet) if value in _HARD_DIETS}
    effective_diet = requested_diet or diet
    exclusions.extend(_HARD_DIETS.get(effective_diet, ()))
    if diet in _HARD_DIETS:
        exclusions.extend(_HARD_DIETS[diet])
    diet = effective_diet
    hard_diet = "비건 식단" if "비건 식단" in hard_diets else "유제품·달걀 허용 채식" if hard_diets else None
    applied_diet = f"{hard_diet} · {diet}" if hard_diet and diet not in _HARD_DIETS else diet
    metric, direction = _DIET_NUTRIENTS.get(diet, (None, 1))
    return {
        "exclusions": list(dict.fromkeys(exclusions)),
        "metric": metric,
        "direction": direction,
        "prefer": _DIET_KEYWORDS.get(diet),
        "avoid": None,
        "diet": applied_diet,
        "strict": bool(exclusions),
        "unknown_source_pattern": r"(^|[^가-힣a-z])(육수|스톡)([^가-힣a-z]|$)" if hard_diets else None,
    }
