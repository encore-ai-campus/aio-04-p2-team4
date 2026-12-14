"""저장 조건·요청 식단과 모든 대체 검색의 필수 제외 규칙."""
import json
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from modules.recipes.config import RecipeError
from modules.recipes.intent import interpret
from modules.recipes.profile_preferences import recommendation_preferences, assert_required_allowed
from modules.recipes.schemas import InterpretedRequest, RecommendationRequest
from modules.recipes.service import recommend
from modules.recipes.tests.test_standard_matching_sql import db, fixtures, add_recipe, execute as fridge_query
from modules.recipes.tests.test_requested_standard_matching import execute as requested_query


def profile(diet='일반 식단',allergy=None,excluded='고수, 고기'):
    return [dict(diet=diet,allergy_status='yes' if allergy else 'no',allergy=allergy,
                 excluded_ingredients=excluded,is_self=True)]


def test_vegan_expands_meat_dairy_eggs_fish_and_saved_exclusions():
    rules=recommendation_preferences(profile('비건 식단'))
    assert {'소고기','돼지고기','닭고기','햄','베이컨','우유','치즈','달걀','계란','멸치','굴소스','꿀','고수','cilantro'} <= set(rules['exclusions'])
    assert rules['avoid'] is None
    assert rules['strict'] is True


def test_lacto_ovo_allows_eggs_and_milk_unless_personally_excluded():
    allowed=recommendation_preferences(profile('유제품·달걀 허용 채식',excluded=''))
    assert '우유' not in allowed['exclusions'] and '계란' not in allowed['exclusions']
    forbidden=recommendation_preferences(profile('유제품·달걀 허용 채식',allergy='우유'))
    assert {'우유','치즈','버터','유청','연유'} <= set(forbidden['exclusions'])
    assert '닭고기' in forbidden['exclusions']


@pytest.mark.parametrize('requested',['일반 식단','유제품·달걀 허용 채식'])
def test_saved_vegan_cannot_be_relaxed(requested):
    with pytest.raises(RecipeError) as error:
        recommendation_preferences(profile('비건 식단'),requested_diet=requested)
    assert error.value.status==422


def test_soft_preference_is_combined_with_saved_vegan_instead_of_replacing_it():
    rules=recommendation_preferences(profile('비건 식단'),requested_diet='저염 식단')
    assert rules['metric']=='sodium_mg'
    assert {'우유','소고기','계란'} <= set(rules['exclusions'])
    assert rules['diet']=='비건 식단 · 저염 식단'


def test_requested_diet_and_exclusions_cannot_remove_saved_allergies():
    rules=recommendation_preferences(profile('고단백 식단',allergy='우유'),['땅콩'],'비건 식단')
    assert rules['diet']=='비건 식단'
    assert {'우유','치즈','소고기','고수','땅콩'} <= set(rules['exclusions'])
    with pytest.raises(RecipeError): assert_required_allowed(['닭고기'],rules)
    with pytest.raises(RecipeError): assert_required_allowed(['계란'],rules)


def test_openai_receives_only_food_settings_and_missing_diet_does_not_drop_vegan():
    rows=profile('일반 식단',allergy='우유')
    rows[0].update(name='DO_NOT_SEND_NAME',email='DO_NOT_SEND_EMAIL')
    answer={'search_text':'비건','ingredients':[],'required_ingredients':[],
            'needs_clarification':False,'excluded_ingredients':[],'use_fridge':True,'requested_diet':None}
    with patch('modules.recipes.intent.setting',side_effect=lambda name,default='':{'OPENAI_API_KEY':'test','OPENAI_LLM_MODEL':'gpt-4.1-mini'}.get(name,default)),patch('modules.recipes.intent.post_json',return_value={'choices':[{'message':{'content':json.dumps(answer)}}]}) as post:
        parsed=interpret('내 냉장고로 비건 레시피 추천해줘',profile_rows=rows)
    assert parsed.requested_diet=='비건 식단'
    content=post.call_args.args[2]['messages'][1]['content']
    assert 'DO_NOT_SEND' not in content
    context=json.loads(content)['profile']
    assert '우유' in context['allergies'] and '닭고기' in context['excluded_ingredients']


def test_profile_is_loaded_before_parser_and_conflicting_required_is_not_searched():
    repo=Mock();repo.profile_context.return_value=profile('비건 식단')
    parsed=InterpretedRequest(search_text='',ingredients=[],required_ingredients=['닭고기'],
        excluded_ingredients=[],use_fridge=True)
    order=[]
    repo.ensure_fridge_access.side_effect=lambda *args:order.append('membership')
    repo.profile_context.side_effect=lambda *args:(order.append('profile') or profile('비건 식단'))
    with patch('modules.recipes.intent.interpret',side_effect=lambda *args,**kwargs:(order.append('llm') or parsed)),pytest.raises(RecipeError) as error:
        recommend(RecommendationRequest(fridge_id=uuid4(),text='닭고기로 요리 추천'),'user',repo)
    assert order==['membership','profile','llm']
    assert error.value.status==422
    repo.recommend_with_requested_ingredients.assert_not_called()


def test_vegan_request_without_required_material_is_passed_to_general_query():
    repo=Mock();repo.profile_context.return_value=profile()
    repo.recommend_by_ingredients.return_value=dict(input_names=['두부'],unrecognized_inputs=[],recipes=[],
        fallback_used=True,primary_match_count=0,minimum_coverage_percent=40,ingredients_version=1,
        embedded_ingredients_version=None,has_restrictions=True,applied_diet='비건 식단')
    parsed=InterpretedRequest(search_text='',ingredients=[],required_ingredients=[],
        excluded_ingredients=[],use_fridge=True,requested_diet='비건 식단')
    fid=uuid4()
    with patch('modules.recipes.intent.interpret',return_value=parsed):
        result=recommend(RecommendationRequest(fridge_id=fid,text='비건 추천해줘'),'user',repo)
    repo.recommend_by_ingredients.assert_called_once_with(str(fid),'user',20,requested_diet='비건 식단')
    assert '조건에 맞는' in result['message']


def dietary_fixtures():
    tables,fid,uid=fixtures('두부,양파')
    added={'milk':'우유','beef':'소고기','chicken':'닭','coriander':'고수','honey':'꿀','tomato':'토마토'}
    tables['recipe_ingredient_dictionary'].extend(dict(ingredient_id=key,name=value) for key,value in added.items())
    tables['recipe_ingredient_aliases'].append(dict(alias='실란트로',ingredient_id='coriander'))
    def recipe(title,ids,raw):
        rid=add_recipe(tables,title,ids)
        tables['recipes'][-1]['ingredients_raw']=raw
        return rid
    return tables,fid,uid,recipe


def test_general_fallback_excludes_vegan_banned_mapped_and_raw_ingredients(db):
    tables,fid,uid,recipe=dietary_fixtures()
    good=recipe('채소 두부 볶음',['fixture-3','fixture-1'],'두부 100g, 양파 50g, 소금 약간')
    recipe('우유 두부',['fixture-3','milk'],'두부, 우유')
    recipe('고기 두부',['fixture-3','beef'],'두부, 소고기')
    recipe('닭 두부',['fixture-3','chicken'],'닭(100g), 두부')
    recipe('고수 두부',['fixture-3','coriander'],'실란트로, 두부')
    recipe('꿀 두부',['fixture-3','honey'],'두부, 꿀')
    recipe('매핑 누락 우유',['fixture-3'],'우유 50mL, 두부')
    recipe('불명확한 원재료',['fixture-3'],None)
    recipe('출처 불명 육수',['fixture-3'],'두부, 육수 100mL')
    result=fridge_query(db,tables,fid,uid,rules=recommendation_preferences(profile('비건 식단')))
    assert result['fallback_used'] is True
    assert [r['id'] for r in result['recipes']]==[good]


def test_requested_ingredient_only_fallback_keeps_all_dietary_restrictions(db):
    tables,fid,uid,recipe=dietary_fixtures()
    tables['fridge_ingredients_current']=[]
    good=recipe('채소 양파',['fixture-1','fixture-2','fixture-4','tomato'],'양파, 당근, 마늘, 토마토')
    recipe('우유 양파',['fixture-1','fixture-2','fixture-4','milk'],'양파, 당근, 마늘, 우유')
    recipe('소고기 양파',['fixture-1','fixture-2','fixture-4','beef'],'양파, 당근, 마늘, 소고기')
    result=requested_query(db,tables,fid,uid,['양파'],rules=recommendation_preferences(profile('비건 식단')))
    assert result['ingredient_only_used'] is True
    assert [r['id'] for r in result['recipes']]==[good]


def test_sql_conflict_uses_standard_ids_even_for_an_alias(db):
    tables,fid,uid,recipe=dietary_fixtures()
    recipe('달걀 요리',['fixture-0'],'계란 1개')
    result=requested_query(db,tables,fid,uid,['계란'],rules=recommendation_preferences(profile('비건 식단')))
    assert result['conflicting_requested_inputs']==['계란']
    assert result['recipes']==[]


def test_lacto_ovo_sql_keeps_milk_and_eggs_but_removes_meat(db):
    tables,fid,uid,recipe=dietary_fixtures()
    kept=recipe('우유 두부',['fixture-3','milk'],'두부, 우유')
    recipe('돼지고기 두부',['fixture-3','beef'],'소고기, 두부')
    result=fridge_query(db,tables,fid,uid,rules=recommendation_preferences(profile('유제품·달걀 허용 채식',excluded='')))
    assert [r['id'] for r in result['recipes']]==[kept]
