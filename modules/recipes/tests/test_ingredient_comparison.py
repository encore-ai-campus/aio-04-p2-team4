"""Presence ranking without core/missing-count eligibility restrictions."""
import json
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from modules.recipes.config import RecipeError
from modules.recipes.ingredient_comparison import _assess, rank_candidates
from modules.recipes.integration import home_card, recipe_answer, home_recipe_provider
from modules.recipes.schemas import RecommendationRequest
from modules.recipes.service import recommend


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','test-key')
    monkeypatch.setenv('OPENAI_LLM_MODEL','gpt-4.1-mini')
    _assess.cache_clear()
    yield
    _assess.cache_clear()


def row(index, raw, similarity=.9):
    return {'id':str(index),'title':f'요리 {index}','ingredients_raw':raw,'similarity':similarity}


def response(groups):
    return {'choices':[{'message':{'content':json.dumps({'results':[
        {'index':i,'ingredients':[{'name':name,'source':name,'status':status} for name,status in items]}
        for i,items in enumerate(groups)]},ensure_ascii=False)}}]}


def test_presence_then_missing_count_then_similarity():
    rows=[row(0,'달걀, 당근',.9),row(1,'달걀, 당근, 대파',.99),row(2,'달걀, 소금',.1),row(3,'달걀, 당근',.95)]
    groups=[[('달걀','available'),('당근','missing')],
            [('달걀','available'),('당근','missing'),('대파','missing')],
            [('달걀','available'),('소금','missing')],
            [('달걀','available'),('당근','missing')]]
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response(groups)):
        result=rank_candidates(rows,['달걀'])
    assert [r['id'] for r in result]==['2','3','0','1']


def test_missing_title_ingredient_and_more_than_two_missing_are_kept():
    recipe=dict(row(1,'달걀, 바나나, 밀가루, 우유, 버터'),title='바나나 달걀빵')
    group=[('달걀','available'),('바나나','missing'),('밀가루','missing'),('우유','missing'),('버터','missing')]
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response([group])):
        result=rank_candidates([recipe],['달걀'])
    assert len(result)==1
    assert result[0]['missing_ingredients']==['바나나','밀가루','우유','버터']


def test_pantry_is_assumed_owned_but_unagreed_seasonings_are_missing():
    pantry=['물','소금','후춧가루','설탕','식초','참기름','식용유','올리브 오일','통깨','맛술','청주','미림','정종','꿀']
    extra=['간장','고춧가루','고추장','마요네즈','물엿','마늘']
    group=[(n,'missing') for n in pantry+extra]
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response([group])):
        result=rank_candidates([row(1,', '.join(pantry+extra))],[])[0]
    assert result['missing_ingredients']==extra


def test_water_is_owned_but_broth_rice_water_and_syrup_are_not():
    group=[('물','unknown'),('닭육수','missing'),('쌀뜨물','missing'),('물엿','missing')]
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response([group])) as post:
        result=rank_candidates([row(1,'물, 닭육수, 쌀뜨물, 물엿')],[])[0]
    assert result['missing_ingredients']==['닭육수','쌀뜨물','물엿']
    assert result['uncertain_ingredients']==[]
    payload=json.loads(post.call_args.args[2]['messages'][1]['content'])
    assert '물' in payload['assumed_pantry']


@pytest.mark.parametrize('owned,required',[
    ('간장','저염간장'),('간장','저염 간장'),('저염간장','간장'),('저염 간장','간장')])
def test_soy_sauce_variants_are_owned_in_both_directions(owned,required):
    # The server applies this rule even when the LLM incorrectly says missing.
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response([[(required,'missing')]])):
        result=rank_candidates([row(1,required)],[owned])[0]
    assert result['ingredient_status']=='complete'
    assert result['missing_ingredients']==[]


def test_unowned_soy_sauce_is_not_assumed_owned_and_duplicates_count_once():
    group=[('간장','available'),('저염 간장','unknown')]
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response([group])):
        result=rank_candidates([row(1,'간장, 저염 간장')],[])[0]
    assert result['ingredient_status']=='missing'
    assert result['missing_ingredients']==['간장']
    assert result['uncertain_ingredients']==[]


def test_quantities_are_not_compared():
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response([
        [('계란','available'),('우유','available')]])) as post:
        result=rank_candidates([row(1,'계란 100개, 우유 500mL')],['달걀','우유'])[0]
    assert result['ingredient_status']=='complete'
    assert '절대 비교' in post.call_args.args[2]['messages'][0]['content']
    assert 'is_core' not in post.call_args.args[2]['response_format']['json_schema']['schema']['$defs']['Item']['properties']


def test_duplicate_ingredients_and_egg_alias_count_once():
    group=[('달걀','available'),('계란','available'),('당근','missing'),('당근','missing')]
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response([group])):
        result=rank_candidates([row(1,'달걀, 계란, 당근')],['달걀'])[0]
    assert result['missing_ingredients']==['당근']


def test_provider_failure_keeps_candidates_explicitly_unverified():
    with patch('modules.recipes.ingredient_comparison.post_json',side_effect=RecipeError('timeout')):
        result=rank_candidates([row(1,'달걀',.4),row(2,'당근',.8)],['달걀'])
    assert [r['id'] for r in result]==['2','1']
    assert all(r['ingredient_status']=='unknown' and r['uncertain_ingredients'] for r in result)


def test_invalid_source_does_not_claim_all_materials_owned():
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response([[('양파','available')]])):
        result=rank_candidates([row(1,'달걀')],['달걀'])
    assert result[0]['ingredient_status']=='unknown'


def test_unknown_candidates_are_kept_after_verified_results():
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response([
        [('달걀','unknown')],[('당근','missing')]])):
        result=rank_candidates([row(1,'달걀',.99),row(2,'당근',.1)],[])
    assert [r['id'] for r in result]==['2','1']


def test_limit_stays_five(monkeypatch):
    monkeypatch.setattr('modules.recipes.ingredient_comparison.COMPARISON_BATCH_SIZE',20)
    with patch('modules.recipes.ingredient_comparison.post_json',return_value=response([[('달걀','available')]]*8)):
        result=rank_candidates([row(i,'달걀',i/10) for i in range(8)],['달걀'],12)
    assert [r['id'] for r in result]==['7','6','5','4','3']


def test_legacy_comparator_is_not_used_by_new_service():
    repo=Mock()
    repo.recommend_by_ingredients.return_value={
        "embedding_text":"달걀","input_names":["달걀"],"unrecognized_inputs":[],
        "recipes":[],"source_stale":False,"ingredients_version":1,"embedded_ingredients_version":1,
        "primary_match_count":0,"fallback_used":True,"minimum_coverage_percent":40}
    with patch('modules.recipes.ingredient_comparison.post_json',side_effect=AssertionError('No OpenAI')):
        result=recommend(RecommendationRequest(fridge_id=uuid4()),'user',repo)
    assert result['recipes']==[]
    repo.search.assert_not_called()


def test_home_and_chat_return_standard_counts_and_missing_names():
    card=home_card(dict(row(1,'바나나'),recipe_id='1',owned_count=4,total_count=5,
        coverage_percent=80,missing_ingredients=['바나나'],unrecognized_inputs=['모르는재료']))
    result=recipe_answer({'recipeCards':[card],'unrecognized_inputs':['모르는재료']})
    assert result['recipeCards'][0]['missing_ingredients']==['바나나']
    assert result['recipeCards'][0]['coverage_percent']==80
    assert result['unrecognized_inputs']==['모르는재료']
    assert result['engine']=='recipe-ingredients'


def test_failed_batch_does_not_discard_successful_batch(monkeypatch):
    monkeypatch.setattr('modules.recipes.ingredient_comparison.COMPARISON_BATCH_SIZE',1)
    def respond(url,key,payload,label):
        raw=json.loads(payload['messages'][1]['content'])['candidates'][0]['ingredients_raw']
        if raw=='당근':
            raise RecipeError('timeout')
        return response([[('달걀','available')]])
    with patch('modules.recipes.ingredient_comparison.post_json',side_effect=respond):
        result=rank_candidates([row(1,'달걀'),row(2,'당근')],['달걀'])
    assert [r['ingredient_status'] for r in result]==['complete','unknown']
