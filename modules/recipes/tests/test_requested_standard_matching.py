"""Requested-ID SQL, boundary policies and chat integration. No paid API calls.

SQL fixtures are CTEs in a READ ONLY transaction; no schema/data writes occur.
"""
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from modules.recipes import intent, service
from modules.recipes.config import EXCLUDED_PANTRY_NAMES, RecipeError
from modules.recipes.integration import home_recipe_provider, recipe_answer, is_recipe_question
from modules.recipes.matching import (REQUESTED_RECOMMENDATION_SQL, REQUESTED_FALLBACK_NOTICE,
    REQUESTED_EMPTY_MESSAGE, FALLBACK_NOTICE)
from modules.recipes.repository import RecipeRepository
from modules.recipes.schemas import RecommendationRequest, InterpretedRequest
from modules.recipes.tests.test_standard_matching_sql import db, TABLES, fixtures, add_recipe, add_pantry


def execute(conn,tables,fid,uid,names,limit=10,*,rules=None):
    query=REQUESTED_RECOMMENDATION_SQL.lstrip()[5:]
    prefix=[]; params=[]
    for name,columns in TABLES.items():
        fixture='fixture_'+name
        prefix.append(f'{fixture} AS (SELECT * FROM jsonb_to_recordset(%s::jsonb) AS x({columns}))')
        params.append(json.dumps(tables[name],ensure_ascii=False))
        query=query.replace('public.'+name,fixture)
    return conn.execute('WITH '+',\n'.join(prefix)+',\n'+query,
        (*params,fid,uid,names,list(EXCLUDED_PANTRY_NAMES),json.dumps(rules or {}),min(limit,10),min(limit,5))).fetchone()


def setup(text=' 양파,당근,두부,계란,계란\n 달걀, , 미인식 '):
    return fixtures(text)


def test_ids_union_aliases_duplicates_and_all_required(db):
    tables,fid,uid=setup()
    accepted=add_recipe(tables,'달걀 양파 요리',['fixture-0','fixture-1','fixture-2','fixture-4','fixture-0'])
    add_recipe(tables,'달걀이 없는 100% 요리',['fixture-1','fixture-2'])
    add_recipe(tables,'양파가 없는 100% 요리',['fixture-0','fixture-2'])
    result=execute(db,tables,fid,uid,['계란','달걀',' 양파 ','양파'])
    assert result['requested_ingredient_ids']==['fixture-0','fixture-1']
    assert result['unrecognized_inputs']==['미인식']
    assert result['unrecognized_requested_inputs']==[]
    assert result['source_stale'] is False
    assert len(result['recipes'])==1
    row=result['recipes'][0]
    assert row['recipe_id']==accepted
    assert (row['owned_count'],row['total_count'],row['coverage_percent'])==(3,4,75)
    assert row['missing_ingredients']==['마늘']


@pytest.mark.parametrize('cached_text',[None,'','마늘,양파,당근,두부'])
def test_requested_search_uses_only_current_available_selected_stock(db,cached_text):
    tables,fid,uid=setup(' 계란 ,계란,달걀, ,\t')
    tables['fridges'][0]['embedding_text']=cached_text
    tables['fridge_ingredients_current'] += [
        dict(fridge_id=fid,ingredient_name='마늘',is_available=False),
        dict(fridge_id=str(uuid4()),ingredient_name='당근',is_available=True),
        dict(fridge_id=fid,ingredient_name=None,is_available=True)]
    rid=add_recipe(tables,'현재 재고 기준',[f'fixture-{i}' for i in range(5)])
    result=execute(db,tables,fid,uid,['양파'])
    assert result['input_names']==['계란','달걀']
    assert result['unrecognized_inputs']==[]
    assert result['source_stale'] is False
    assert result['ingredients_version']!=result['embedded_ingredients_version']
    row=result['recipes'][0]
    assert row['recipe_id']==rid
    assert (row['owned_count'],row['total_count'],row['coverage_percent'])==(2,5,40)
    assert row['missing_ingredients']==['당근','두부','마늘']


def test_empty_current_stock_never_reuses_cached_ingredients(db):
    tables,fid,uid=setup(None)
    tables['fridges'][0]['embedding_text']='달걀,양파,당근,두부'
    add_recipe(tables,'지정 재료만 보유',['fixture-0','fixture-1','fixture-2','fixture-3'])
    result=execute(db,tables,fid,uid,['계란'])
    assert result['input_names']==[]
    assert result['coverage_match_count']==0
    assert result['ingredient_only_used'] is True
    assert len(result['recipes'])==1
    assert result['recipes'][0]['coverage_percent'] is None


@pytest.mark.parametrize('primary_count',[3,4,14])
def test_threshold_counts_before_limit_and_requested_cap(db,primary_count):
    tables,fid,uid=setup('양파,당근')
    primary={add_recipe(tables,f'상위 {i:02}',['fixture-0','fixture-1','fixture-2','fixture-4']) for i in range(primary_count)}
    relaxed=add_recipe(tables,'정확히 40%',['fixture-0','fixture-1','fixture-2','fixture-3','fixture-4'])
    # The upper candidates own egg/onion/carrot (3/4). The lower owns only
    # egg/onion (2/5), including the exact 40% boundary.
    tables['recipe_ingredient_dictionary'] += [dict(ingredient_id=f'extra-{i}',name=f'미보유{i}') for i in range(4)]
    for m in tables['recipe_ingredient_mappings']:
        if m['recipe_id']==relaxed and m['ingredient_id']=='fixture-2': m['ingredient_id']='extra-0'
    result=execute(db,tables,fid,uid,['계란'],limit=2 if primary_count==4 else 20)
    assert result['primary_match_count']==primary_count
    assert result['fallback_used']==(primary_count<=3)
    ids=[r['recipe_id'] for r in result['recipes']]
    assert len(ids)==len(set(ids))
    if primary_count==3:
        assert ids[-1]==relaxed
        assert result['recipes'][-1]['coverage_percent']==40
    else:
        assert set(ids)<=primary
    assert len(ids)==(4 if primary_count==3 else 2 if primary_count==4 else 10)


def test_requested_pantry_still_must_be_present_but_is_not_counted(db):
    tables,fid,uid=setup('')
    pantry=add_pantry(tables)
    accepted=add_recipe(tables,'물 달걀',['fixture-0']+pantry)
    add_recipe(tables,'물 없는 달걀',['fixture-0'])
    result=execute(db,tables,fid,uid,['계란','맑은물'])
    assert result['unrecognized_requested_inputs']==[]
    assert [r['recipe_id'] for r in result['recipes']]==[accepted]
    assert result['recipes'][0]['total_count']==1
    assert result['recipes'][0]['coverage_percent']==100


def test_under_forty_only_then_ingredient_only_fallback_five_stable(db):
    tables,fid,uid=setup(None)
    expected=[]
    for i in range(8):
        expected.append(add_recipe(tables,f'대체 {i}',['fixture-0','fixture-1','fixture-2','fixture-3']))
    add_recipe(tables,'요청 재료 없음',['fixture-1'])
    before=json.dumps(tables,sort_keys=True)
    result=execute(db,tables,fid,uid,['계란'])
    assert result['coverage_match_count']==0
    assert result['ingredient_only_used'] is True
    assert result['minimum_coverage_percent'] is None
    assert [r['recipe_id'] for r in result['recipes']]==expected[:5]
    assert all(r['coverage_percent'] is None and r['missing_ingredients'] is None for r in result['recipes'])
    assert json.dumps(tables,sort_keys=True)==before


def test_forty_or_more_prevents_ingredient_only_fallback(db):
    tables,fid,uid=setup('')
    accepted=add_recipe(tables,'50%',['fixture-0','fixture-1'])
    add_recipe(tables,'25%',['fixture-0','fixture-1','fixture-2','fixture-3'])
    result=execute(db,tables,fid,uid,['달걀'])
    assert result['coverage_match_count']==1
    assert result['ingredient_only_used'] is False
    assert [r['recipe_id'] for r in result['recipes']]==[accepted]


@pytest.mark.parametrize('unknown',['사전에없는재료',"달걀'); DELETE FROM public.fridges; --"])
def test_unknown_required_does_not_search_partial_or_fallback(db,unknown):
    tables,fid,uid=setup()
    add_recipe(tables,'달걀 요리',['fixture-0'])
    result=execute(db,tables,fid,uid,['계란',unknown])
    assert result['recipes']==[]
    assert result['unrecognized_requested_inputs']==[unknown]


def test_ambiguous_alias_requires_confirmation(db):
    tables,fid,uid=setup()
    tables['recipe_ingredient_aliases'] += [dict(alias='중복이름',ingredient_id=i) for i in ['fixture-0','fixture-1']]
    add_recipe(tables,'둘 다 있는 요리',['fixture-0','fixture-1'])
    result=execute(db,tables,fid,uid,['중복이름'])
    assert result['recipes']==[]
    assert result['ambiguous_requested_inputs']==['중복이름']


def test_no_recipe_including_all_ids_and_unauthorized_fridge(db):
    tables,fid,uid=setup()
    add_recipe(tables,'달걀만',['fixture-0'])
    assert execute(db,tables,fid,uid,['계란','마늘'])['recipes']==[]
    assert execute(db,tables,fid,str(uuid4()),['계란']) is None


def parsed(names):
    return InterpretedRequest(search_text='',ingredients=[],required_ingredients=names,
        needs_clarification=False,excluded_ingredients=[],use_fridge=False)


def result_row(rows=None,unknown=None,ingredient_only=False):
    return dict(input_names=['달걀'],unrecognized_inputs=[],
        unrecognized_requested_inputs=unknown or [],ambiguous_requested_inputs=[],
        requested_ingredient_ids=['db-id'],requested_ingredients=['달걀'],
        recipes=rows or [],ingredients_version=2,embedded_ingredients_version=1,
        source_stale=False,primary_match_count=0,coverage_match_count=0 if ingredient_only else len(rows or []),
        ingredient_only_used=ingredient_only,fallback_used=True,minimum_coverage_percent=None if ingredient_only else 40)


@pytest.mark.parametrize('ingredient_only',[False,True])
def test_chat_passes_text_preserves_policy_and_only_db_cards(ingredient_only):
    fid,rid=str(uuid4()),str(uuid4()); repo=Mock()
    repo.profile_context.return_value=[]
    row=dict(id=rid,recipe_id=rid,title='DB에 저장된 요리',owned_count=None if ingredient_only else 1,
        total_count=None if ingredient_only else 2,coverage_percent=None if ingredient_only else 50,
        missing_ingredients=None if ingredient_only else ['양파'])
    repo.recommend_with_requested_ingredients.return_value=result_row([row],ingredient_only=ingredient_only)
    with patch('modules.recipes.integration.RecipeRepository',return_value=repo), \
         patch.object(intent,'interpret',return_value=parsed(['계란','계란'])), \
         patch.object(intent,'result_guidance',side_effect=lambda r:r['message']):
        result=home_recipe_provider(SimpleNamespace(connection=Mock()),fid,'user','계란으로 요리 추천해줘',include_metadata=True)
    repo.recommend_with_requested_ingredients.assert_called_once_with(fid,'user',['계란'],20)
    repo.recommend_by_ingredients.assert_not_called()
    repo.save_fridge_vector.assert_not_called()
    answer=recipe_answer(result)
    assert result['source_stale'] is False
    assert result['warnings']==[]
    assert answer['matches']==[rid]
    assert answer['ingredient_only_used']==ingredient_only
    assert answer['text'] == (REQUESTED_FALLBACK_NOTICE if ingredient_only else '만들어보세요!🍆🥕🥔🫛🫑(보유율 40%이상인 레시피들로 추천해요😊)')
    assert '지정한 재료' in answer['notice'] if not ingredient_only else '보유율과 수량은 적용하지' in answer['notice']


def test_unknown_required_is_a_successful_clarification_not_empty_recipe_message():
    repo=Mock(); repo.recommend_with_requested_ingredients.return_value=result_row(unknown=['새로운이름'])
    repo.profile_context.return_value=[]
    with patch.object(intent,'interpret',return_value=parsed(['새로운이름'])),patch.object(intent,'result_guidance') as guidance:
        result=service.recommend(RecommendationRequest(fridge_id=uuid4(),text='새로운이름으로 요리 추천해줘'),'user',repo)
    assert result['needs_clarification']
    assert '새로운이름' in recipe_answer(result)['text']
    assert REQUESTED_EMPTY_MESSAGE not in recipe_answer(result)['text']
    guidance.assert_not_called()


def test_no_matching_recipe_exact_message_and_no_api_error_as_empty():
    repo=Mock(); repo.recommend_with_requested_ingredients.return_value=result_row(ingredient_only=True)
    repo.profile_context.return_value=[]
    with patch.object(intent,'interpret',return_value=parsed(['계란'])), \
         patch.object(intent,'result_guidance',side_effect=lambda r:r['message']):
        result=service.recommend(RecommendationRequest(fridge_id=uuid4(),text='계란 요리 추천해줘'),'user',repo)
    assert recipe_answer(result)['text']==REQUESTED_EMPTY_MESSAGE
    with patch.object(intent,'interpret',side_effect=RecipeError('네트워크 오류',503)),pytest.raises(RecipeError) as error:
        service.recommend(RecommendationRequest(fridge_id=uuid4(),text='계란 요리 추천해줘'),'user',repo)
    assert error.value.status==503


def test_access_check_precedes_openai():
    repo=Mock();repo.ensure_fridge_access.side_effect=RecipeError('forbidden',404)
    with patch.object(intent,'interpret') as interpret,pytest.raises(RecipeError):
        service.recommend(RecommendationRequest(fridge_id=uuid4(),text='전복 요리 추천해줘'),'user',repo)
    interpret.assert_not_called()


@pytest.mark.parametrize('text',['레시피 추천해줘','지금 냉장고에 있는 재료로 만들 수 있는 레시피 추천해줘','내 냉장고 재료로 레시피 추천해줘','뭐 먹을까?'])
def test_generic_requests_keep_twenty_without_openai(text):
    from modules.recipes.tests.test_required_ingredients import snapshot
    repo=Mock();repo.recommend_by_ingredients.return_value=snapshot()
    with patch.object(intent,'interpret',side_effect=AssertionError('No model on generic path')):
        service.recommend(RecommendationRequest(fridge_id=uuid4(),text=text),'user',repo)
    assert repo.recommend_by_ingredients.call_args.args[2]==20


@pytest.mark.parametrize('text',['전복으로 만들 수 있는 요리 추천해줘.','닭고기가 들어간 레시피 알려줘.','전복이랑 새우로 요리 추천해줘','새우 요리 알려줘','전복이랑 새우로 만들어줘'])
def test_specific_requests_are_routed_to_recipe_parser(text):
    assert is_recipe_question(text)
    assert not intent.is_generic_fridge_request(text)


def test_parser_preserves_verbatim_ingredients_and_rejects_guesses(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','test-key')
    for names in [['전복','새우'],['사전에서추측한재료']]:
        response={'choices':[{'message':{'content':parsed(names).model_dump_json()}}]}
        with patch.object(intent,'post_json',return_value=response):
            if names==['전복','새우']:
                assert intent.interpret('전복이랑 새우 요리 추천해줘').required_ingredients==names
            else:
                with pytest.raises(RecipeError) as error:
                    intent.interpret('생소한이름으로 레시피 추천해줘')
                assert error.value.status==422


def test_recipe_http_preserves_clarification_and_network_errors(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from modules.recipes import router as routes
    app=FastAPI();app.include_router(routes.router)
    monkeypatch.setattr(routes,'optional_user',lambda request,response:'authenticated-user')
    fid=str(uuid4())
    with TestClient(app) as client:
        with patch.object(routes,'recommend',return_value={'mode':'fridge','fridge_id':fid,'recipes':[],
            'count':0,'needs_clarification':True,'message':'재료명을 확인해 주세요.'}):
            result=client.post('/api/recipes/recommend',json={'fridge_id':fid,'text':'전복 요리 추천해줘'})
            assert result.status_code==200
            assert result.json()['needs_clarification']
        with patch.object(routes,'recommend',side_effect=RecipeError('OpenAI 응답 오류',503)):
            result=client.post('/api/recipes/recommend',json={'fridge_id':fid,'text':'전복 요리 추천해줘'})
            assert result.status_code==503
            assert result.json()=={'detail':'OpenAI 응답 오류'}


def test_result_llm_is_same_model_and_cannot_invent_recipes(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','test-key');monkeypatch.setenv('OPENAI_LLM_MODEL','existing-model')
    result=dict(message=REQUESTED_FALLBACK_NOTICE,recommendation_mode='requested_ingredient_only',
        count=1,recipes=[{'recipe_id':'only-db-id'}],requested_ingredients=['전복'],minimum_coverage_percent=None,fallback_used=True)
    response={'choices':[{'message':{'content':json.dumps({'message':REQUESTED_FALLBACK_NOTICE})}}]}
    with patch.object(intent,'post_json',return_value=response) as post:
        assert intent.result_guidance(result)==REQUESTED_FALLBACK_NOTICE
    payload=post.call_args.args[2]
    assert payload['model']=='existing-model'
    assert payload['response_format']['json_schema']['schema']['properties']['message']['enum']==[REQUESTED_FALLBACK_NOTICE]
    response['choices'][0]['message']['content']=json.dumps({'message':'DB에 없는 요리 추천'})
    with patch.object(intent,'post_json',return_value=response),pytest.raises(RecipeError):
        intent.result_guidance(result)


def test_live_requested_query_read_only_and_access(db):
    before=db.execute('''SELECT
        (SELECT md5(string_agg(md5(to_jsonb(f)::text),'' ORDER BY f.id)) FROM public.fridges f) AS fridges,
        (SELECT md5(string_agg(to_jsonb(i)::text,'' ORDER BY to_jsonb(i)::text)) FROM public.fridge_ingredients_current i) AS inventory,
        (SELECT md5(string_agg(md5(to_jsonb(e)::text),'' ORDER BY e.recipe_id)) FROM public.recipe_embeddings e) AS embeddings,
        (SELECT count(*) FROM public.recipe_ingredient_mappings) AS mappings''').fetchone()
    member=db.execute('''SELECT f.id,m.user_id FROM public.fridges f JOIN public.fridge_members m ON m.fridge_id=f.id
        WHERE f.use_yn AND m.use_yn ORDER BY f.id LIMIT 1''').fetchone()
    if not member: pytest.skip('No fridge to verify')
    repo=RecipeRepository(db)
    result=repo.recommend_with_requested_ingredients(str(member['id']),str(member['user_id']),['전복'],20)
    assert len(result['recipes']) <= (5 if result['ingredient_only_used'] else 10)
    if result['recipes']:
        ids=[r['recipe_id'] for r in result['recipes']]
        counts=db.execute('''SELECT recipe_id,count(DISTINCT ingredient_id) AS n
            FROM public.recipe_ingredient_mappings WHERE recipe_id=ANY(%s::uuid[]) AND ingredient_id=ANY(%s::text[])
            GROUP BY recipe_id''',(ids,result['requested_ingredient_ids'])).fetchall()
        assert len(counts)==len(ids)
        assert all(r['n']==len(result['requested_ingredient_ids']) for r in counts)
    with pytest.raises(RecipeError) as denied:
        repo.recommend_with_requested_ingredients(str(member['id']),str(uuid4()),['전복'],10)
    assert denied.value.status==404
    after=db.execute('''SELECT
        (SELECT md5(string_agg(md5(to_jsonb(f)::text),'' ORDER BY f.id)) FROM public.fridges f) AS fridges,
        (SELECT md5(string_agg(to_jsonb(i)::text,'' ORDER BY to_jsonb(i)::text)) FROM public.fridge_ingredients_current i) AS inventory,
        (SELECT md5(string_agg(md5(to_jsonb(e)::text),'' ORDER BY e.recipe_id)) FROM public.recipe_embeddings e) AS embeddings,
        (SELECT count(*) FROM public.recipe_ingredient_mappings) AS mappings''').fetchone()
    assert before==after


def test_saved_exclusions_apply_to_requested_ingredient_fallback(db):
    tables, fid, uid = fixtures("두부")
    add_recipe(tables, "계란과 양파", ["fixture-0", "fixture-1", "fixture-2", "fixture-4"])
    allowed = add_recipe(tables, "양파와 재료", ["fixture-1", "fixture-2", "fixture-4"])
    result = execute(db, tables, fid, uid, ["양파"], rules={"exclusions": ["계란"]})
    assert result["ingredient_only_used"]
    assert [str(row["id"]) for row in result["recipes"]] == [allowed]
