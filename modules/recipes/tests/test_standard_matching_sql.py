"""Run the production aggregate over CTE fixtures in a READ ONLY transaction.

Set AIMEAL_READONLY_TEST_DATABASE_URL explicitly. No tables, rows, policies or
functions are created/changed, including in the hosted project.
"""
import json
import os
import re
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
import pytest

from modules.recipes.matching import RECOMMENDATION_SQL
from modules.recipes.repository import RecipeRepository
from modules.recipes.config import EXCLUDED_PANTRY_NAMES, RecipeError


@pytest.fixture
def db():
    url=os.getenv('AIMEAL_READONLY_TEST_DATABASE_URL')
    if not url:
        pytest.skip('Explicit read-only PostgreSQL test URL required')
    with psycopg.connect(url,connect_timeout=15,options='-c default_transaction_read_only=on',row_factory=dict_row) as conn:
        yield conn


TABLES={
    'fridges':'id uuid, embedding_text text, ingredients_version integer, embedded_ingredients_version integer, use_yn boolean',
    'fridge_members':'fridge_id uuid, user_id uuid, use_yn boolean',
    'fridge_ingredients_current':'fridge_id uuid, ingredient_name text, is_available boolean',
    'recipe_ingredient_dictionary':'ingredient_id text, name text',
    'recipe_ingredient_aliases':'alias text, ingredient_id text',
    'recipe_ingredient_mappings':'recipe_id uuid, ingredient_id text',
    'recipes':'id uuid,title text,cooking_method text,dish_type text,energy_kcal numeric,cover_small_source_url text,ingredients_raw text,source_hashtag text,sodium_mg numeric,protein_g numeric,carbohydrate_g numeric,use_yn boolean',
}


def fixtures(text=' 달걀,계란, 달걀\n 양파,당근,두부, ??? , ,\r\n'):
    fid,uid=str(uuid4()),str(uuid4())
    names=['달걀','양파','당근','두부','마늘']
    tables={name:[] for name in TABLES}
    tables['fridges']=[dict(id=fid,embedding_text='오래된 재료 목록',ingredients_version=19,embedded_ingredients_version=5,use_yn=True)]
    tables['fridge_members']=[dict(fridge_id=fid,user_id=uid,use_yn=True)]
    tables['fridge_ingredients_current']=[dict(fridge_id=fid,ingredient_name=name,is_available=True)
        for name in re.split(r'[,\n\r]+',text or '')]
    tables['recipe_ingredient_dictionary']=[dict(ingredient_id=f'fixture-{i}',name=name) for i,name in enumerate(names)]
    tables['recipe_ingredient_aliases']=[dict(alias='계란',ingredient_id='fixture-0'),dict(alias='달걀',ingredient_id='fixture-0')]
    return tables,fid,uid


def add_recipe(tables,title,ids):
    rid=str(uuid4())
    tables['recipes'].append(dict(id=rid,title=title,use_yn=True))
    tables['recipe_ingredient_mappings'].extend(dict(recipe_id=rid,ingredient_id=i) for i in ids)
    return rid


def execute(conn,tables,fid,uid,limit=20,*,rules=None):
    # Each fixture shadows one input relation; the aggregate, auth predicate,
    # deduplication, integer threshold, arrays and ranking are the production SQL.
    prefix=[]
    parameters=[]
    query=RECOMMENDATION_SQL.lstrip()[len('WITH '):]
    for name,columns in TABLES.items():
        fixture='fixture_'+name
        prefix.append(f'{fixture} AS (SELECT * FROM jsonb_to_recordset(%s::jsonb) AS x({columns}))')
        parameters.append(json.dumps(tables[name],ensure_ascii=False))
        query=query.replace('public.'+name,fixture)
    query='WITH '+',\n'.join(prefix)+',\n'+query
    return conn.execute(query,(*parameters,fid,uid,list(EXCLUDED_PANTRY_NAMES),json.dumps(rules or {}),limit)).fetchone()


def test_aliases_duplicates_exact_seventy_five_and_missing_unknown(db):
    tables,fid,uid=fixtures()
    ids=[r['ingredient_id'] for r in tables['recipe_ingredient_dictionary']]
    accepted=add_recipe(tables,'정확히 75%',[ids[0],ids[1],ids[2],ids[4]]+ids[:2])
    add_recipe(tables,'40% 미만 제외',[ids[4]])
    add_recipe(tables,'매핑 없음',[])
    result=execute(db,tables,fid,uid)
    assert result['input_names']==['???','계란','달걀','당근','두부','양파']
    assert result['unrecognized_inputs']==['???']
    assert result['source_stale'] is False
    assert len(result['recipes'])==1
    row=result['recipes'][0]
    assert row['recipe_id']==accepted
    assert (row['owned_count'],row['total_count'],row['coverage_percent'])==(3,4,75)
    assert row['missing_ingredients']==['마늘']


def add_pantry(tables):
    # Water is found only through an alias; salt is found through its standard name.
    names=['정제수','소금','후추','설탕']
    ids=[str(uuid4()) for _ in names]
    tables['recipe_ingredient_dictionary'] += [dict(ingredient_id=i,name=n) for i,n in zip(ids,names)]
    tables['recipe_ingredient_aliases'] += [
        dict(alias='물',ingredient_id=ids[0]),dict(alias='맑은물',ingredient_id=ids[0]),
        dict(alias='꽃소금',ingredient_id=ids[1]),dict(alias='후춧가루',ingredient_id=ids[2])]
    return ids


@pytest.mark.parametrize('owns_pantry',[False,True])
def test_five_regular_four_pantry_means_four_of_five_eighty(db,owns_pantry):
    tables,fid,uid=fixtures()
    general=[r['ingredient_id'] for r in tables['recipe_ingredient_dictionary']]
    pantry=add_pantry(tables)
    rid=add_recipe(tables,'일반 5종과 양념 4종',general+pantry+general[:2]+pantry[:2])
    add_recipe(tables,'양념만으로 통과시키지 않음',[general[4]]+pantry)
    if owns_pantry:
        tables['fridge_ingredients_current'] += [dict(fridge_id=fid,ingredient_name=name,is_available=True)
            for name in ['정제수','꽃소금','후춧가루','설탕']]
    result=execute(db,tables,fid,uid)
    assert len(result['recipes'])==1
    row=result['recipes'][0]
    assert row['recipe_id']==rid
    assert (row['owned_count'],row['total_count'],row['coverage_percent'])==(4,5,80)
    assert row['missing_ingredients']==['마늘']
    assert result['unrecognized_inputs']==['???']


def test_same_id_aliases_are_excluded_and_remain_recognized(db):
    tables,fid,uid=fixtures('달걀, 맑은물, 꽃소금, 후춧가루, 미인식')
    pantry=add_pantry(tables)
    add_recipe(tables,'동의어 제외',['fixture-0']+pantry)
    result=execute(db,tables,fid,uid)
    assert result['unrecognized_inputs']==['미인식']
    row=result['recipes'][0]
    assert (row['owned_count'],row['total_count'],row['coverage_percent'])==(1,1,100)
    assert row['missing_ingredients']==[]


def test_pantry_only_recipe_and_unmapped_recipe_are_excluded(db):
    tables,fid,uid=fixtures('맑은물, 꽃소금, 미인식')
    pantry=add_pantry(tables)
    add_recipe(tables,'양념만 있음',pantry+pantry)
    add_recipe(tables,'매핑 없음',[])
    result=execute(db,tables,fid,uid)
    assert result['recipes']==[]
    assert result['unrecognized_inputs']==['미인식']


def test_excluded_ids_follow_current_dictionary_mapping(db):
    tables,fid,uid=fixtures('계란')
    pantry=add_pantry(tables)
    add_recipe(tables,'동적 ID',['fixture-0']+pantry)
    first=execute(db,tables,fid,uid)['recipes']
    remap={i:str(uuid4()) for i in pantry}
    for table in ['recipe_ingredient_dictionary','recipe_ingredient_aliases','recipe_ingredient_mappings']:
        for item in tables[table]:
            item['ingredient_id']=remap.get(item['ingredient_id'],item['ingredient_id'])
    assert execute(db,tables,fid,uid)['recipes']==first


@pytest.mark.parametrize('text',[None,'',' , \n\r\t,','미인식'])
def test_null_empty_and_no_matches_keep_response_shape(db,text):
    tables,fid,uid=fixtures(text)
    add_recipe(tables,'달걀 요리',['fixture-0'])
    result=execute(db,tables,fid,uid)
    assert result['recipes']==[]
    assert result['unrecognized_inputs']==(['미인식'] if text=='미인식' else [])


@pytest.mark.parametrize('cached_text',[None,'','고갈된예전재료'])
def test_current_inventory_wins_over_stale_or_null_embedding_text(db,cached_text):
    tables,fid,uid=fixtures('계란, 양파, 당근, 두부')
    tables['fridges'][0]['embedding_text']=cached_text
    add_recipe(tables,'현재 재료',[f'fixture-{i}' for i in range(5)])
    result=execute(db,tables,fid,uid)
    assert result['source_stale'] is False
    assert result['ingredients_version']!=result['embedded_ingredients_version']
    assert result['unrecognized_inputs']==[]
    assert result['input_names']==['계란','당근','두부','양파']
    row=result['recipes'][0]
    assert (row['owned_count'],row['total_count'],row['coverage_percent'])==(4,5,80)


def test_only_selected_available_names_are_read_and_deduplicated(db):
    tables,fid,uid=fixtures(' 달걀 ,달걀,계란,양파,당근,두부, 미인식 ')
    tables['fridge_ingredients_current'] += [
        dict(fridge_id=fid,ingredient_name='마늘',is_available=False),
        dict(fridge_id=str(uuid4()),ingredient_name='마늘',is_available=True),
        dict(fridge_id=fid,ingredient_name='다른미보유재료',is_available=False),
        dict(fridge_id=fid,ingredient_name=None,is_available=True),
        dict(fridge_id=fid,ingredient_name=' \t\r\n ',is_available=True)]
    add_recipe(tables,'현재 재료',[f'fixture-{i}' for i in range(5)])
    result=execute(db,tables,fid,uid)
    assert result['unrecognized_inputs']==['미인식']
    assert len(result['recipes'])==1
    row=result['recipes'][0]
    assert (row['owned_count'],row['total_count'])==(4,5)
    assert row['missing_ingredients']==['마늘']


def test_empty_current_inventory_never_reuses_old_cached_names(db):
    tables,fid,uid=fixtures(None)
    tables['fridges'][0]['embedding_text']='달걀,양파,당근,두부,마늘'
    add_recipe(tables,'과거에는 만들 수 있던 요리',[f'fixture-{i}' for i in range(5)])
    result=execute(db,tables,fid,uid)
    assert result['input_names']==[]
    assert result['unrecognized_inputs']==[]
    assert result['recipes']==[]


def test_membership_cannot_be_bypassed_even_by_admin_connection(db):
    tables,fid,uid=fixtures()
    assert execute(db,tables,fid,str(uuid4())) is None
    tables['fridge_members'][0]['use_yn']=False
    assert execute(db,tables,fid,uid) is None
    tables['fridge_members'][0]['use_yn']=True
    tables['fridges'][0]['use_yn']=False
    assert execute(db,tables,fid,uid) is None


def test_sort_coverage_then_missing_count_title_id_and_limit(db):
    tables,fid,uid=fixtures()
    ids=[r['ingredient_id'] for r in tables['recipe_ingredient_dictionary']]
    perfect=add_recipe(tables,'완전 보유',ids[:2])
    for title in ['나','가','가']:
        add_recipe(tables,title,ids)
    tables['recipe_ingredient_dictionary'] += [dict(ingredient_id=f'extra-{i}',name=f'추가{i}') for i in range(5)]
    tables['fridge_ingredients_current'] += [dict(fridge_id=fid,ingredient_name=f'추가{i}',is_available=True) for i in range(4)]
    large=add_recipe(tables,'더 많은 부족 재료',ids+[f'extra-{i}' for i in range(5)])
    result=execute(db,tables,fid,uid)
    rows=result['recipes']
    assert rows[0]['id']==perfect
    tied=[r for r in rows if r['title']=='가']
    assert [r['id'] for r in tied]==sorted(r['id'] for r in tied)
    assert [r['title'] for r in rows]==['완전 보유','가','가','나','더 많은 부족 재료']
    assert rows[-1]['id']==large
    assert len(execute(db,tables,fid,uid,2)['recipes'])==2


def test_rounded_seventy_five_does_not_count_as_primary(db):
    tables,fid,uid=fixtures(','.join(f'성분{i}' for i in range(14999)))
    tables['recipe_ingredient_dictionary']=[dict(ingredient_id=str(i),name=f'성분{i}') for i in range(20000)]
    add_recipe(tables,'반올림하면 75%', [str(i) for i in range(20000)])
    assert db.execute('SELECT round(100.0*14999/20000,2) AS display').fetchone()['display']==75
    result=execute(db,tables,fid,uid)
    assert result['primary_match_count']==0
    assert result['fallback_used'] is True
    assert result['minimum_coverage_percent']==40
    assert len(result['recipes'])==1


def test_default_twenty_and_quantity_independent(db):
    tables,fid,uid=fixtures('계란')
    for i in range(23):
        add_recipe(tables,f'요리{i:02}',['fixture-0','fixture-0'])
    for mapping in tables['recipe_ingredient_mappings']:
        mapping.update(quantity=999999,unit='g',preparation='어떤 손질 상태')
    rows=execute(db,tables,fid,uid)['recipes']
    assert len(rows)==20
    assert all(r['owned_count']==r['total_count']==1 for r in rows)


@pytest.mark.parametrize('primary_count',[0,1,3,4,25])
@pytest.mark.parametrize('limit',[2,20])
def test_fallback_threshold_uses_complete_active_count_before_limit(db,primary_count,limit):
    tables,fid,uid=fixtures('계란,양파,당근')
    ids=[r['ingredient_id'] for r in tables['recipe_ingredient_dictionary']]
    tables['recipe_ingredient_dictionary'].append(dict(ingredient_id='extra',name='추가미보유'))
    primary={add_recipe(tables,f'상위 {i:02}',[ids[0],ids[1],ids[2],ids[3],ids[0]]) for i in range(primary_count)}
    half=add_recipe(tables,'50% 후보',[ids[0],ids[1],ids[3],ids[4]])
    forty=add_recipe(tables,'정확히 40%',[ids[0],ids[1],ids[3],ids[4],'extra'])
    below=add_recipe(tables,'40% 미만',[ids[0],ids[3],ids[4]])
    inactive=add_recipe(tables,'비활성 상위 후보',[ids[0]])
    next(r for r in tables['recipes'] if r['id']==inactive)['use_yn']=False
    result=execute(db,tables,fid,uid,limit)
    assert result['primary_match_count']==primary_count
    assert result['fallback_used']==(primary_count<=3)
    assert result['minimum_coverage_percent']==(40 if primary_count<=3 else 75)
    rows=result['recipes']
    returned={r['recipe_id'] for r in rows}
    assert len(rows)==len(returned)==min(limit,primary_count+(2 if primary_count<=3 else 0))
    assert below not in returned and inactive not in returned
    if primary_count>=4:
        assert returned<=primary
        assert all(r['owned_count']*4>=r['total_count']*3 for r in rows)
    elif limit==20:
        assert returned==primary|{half,forty}
        assert {r['recipe_id'] for r in rows[:primary_count]}==primary
        assert rows[-1]['coverage_percent']==40


def test_rounded_forty_but_actual_below_is_excluded(db):
    tables,fid,uid=fixtures(','.join(f'성분{i}' for i in range(7999)))
    tables['recipe_ingredient_dictionary']=[dict(ingredient_id=str(i),name=f'성분{i}') for i in range(20000)]
    add_recipe(tables,'반올림하면 40%', [str(i) for i in range(20000)])
    assert db.execute('SELECT round(100.0*7999/20000,2) AS display').fetchone()['display']==40
    result=execute(db,tables,fid,uid)
    assert result['primary_match_count']==0
    assert result['fallback_used'] is True
    assert result['recipes']==[]


def test_http_response_and_auth_boundary_over_real_sql(db,monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from modules.recipes.router import router
    import modules.recipes.router as routes
    import modules.recipes.service as service
    tables,fid,uid=fixtures()
    add_recipe(tables,'80% 요리',[f'fixture-{i}' for i in range(5)])
    repo=RecipeRepository(db)
    def recommend(fridge,user,limit):
        row=execute(db,tables,fridge,user,limit)
        if row is None:
            raise RecipeError('not found',404)
        return row
    monkeypatch.setattr(repo,'recommend_by_ingredients',recommend)
    monkeypatch.setattr(service,'RecipeRepository',lambda:repo)
    app=FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        # No Supabase credentials or authentication bypass is installed in the app.
        assert client.post('/api/recipes/recommend',json={'fridge_id':fid,'mode':'text'}).status_code==401
        monkeypatch.setattr(routes,'optional_user',lambda request,response:uid)
        response=client.post('/api/recipes/recommend',json={'fridge_id':fid})
        assert response.status_code==200
        result=response.json()
        assert result['count']==1
        assert result['unrecognized_inputs']==['???']
        assert result['recipes'][0]['coverage_percent']==80
        assert result['recipes'][0]['missing_ingredients']==['마늘']
        assert result['recipes'][0]['unrecognized_inputs']==['???']
        assert result['recipes'][0]['recipe_id']==tables['recipes'][0]['id']
        monkeypatch.setattr(routes,'optional_user',lambda request,response:str(uuid4()))
        assert client.post('/api/recipes/recommend',json={'fridge_id':fid}).status_code==404


def test_live_server_role_dictionary_and_access_are_read_only(db):
    # Run the actual repository against the existing project without changing it.
    before=db.execute("""SELECT
        (SELECT md5(string_agg(md5(to_jsonb(f)::text),'' ORDER BY f.id)) FROM public.fridges f) AS fridges,
        (SELECT md5(string_agg(md5(to_jsonb(e)::text),'' ORDER BY e.recipe_id)) FROM public.recipe_embeddings e) AS embeddings,
        (SELECT count(*) FROM public.recipe_ingredient_mappings) AS mappings""").fetchone()
    member=db.execute('''SELECT f.id,m.user_id FROM public.fridges f JOIN public.fridge_members m ON m.fridge_id=f.id
                         WHERE f.use_yn AND m.use_yn ORDER BY f.id LIMIT 1''').fetchone()
    if not member:
        pytest.skip('No live fridge membership to verify')
    repo=RecipeRepository(db)
    result=repo.recommend_by_ingredients(str(member['id']),str(member['user_id']),20)
    assert result['fridge_id']==str(member['id'])
    assert len(result['recipes'])<=20
    if result['primary_match_count']>=4:
        assert all(r['owned_count']*4>=r['total_count']*3 for r in result['recipes'])
    else:
        assert all(r['owned_count']*5>=r['total_count']*2 for r in result['recipes'])
    with pytest.raises(RecipeError) as denied:
        repo.recommend_by_ingredients(str(member['id']),str(uuid4()),20)
    assert denied.value.status==404
    aliases=db.execute('''SELECT a.alias,a.ingredient_id FROM public.recipe_ingredient_aliases a
                           WHERE a.alias=ANY(%s::text[])''',(['계란','달걀','키위','참다래'],)).fetchall()
    aliases={r['alias']:r['ingredient_id'] for r in aliases}
    assert aliases['계란']==aliases['달걀']
    assert aliases['키위']!=aliases['참다래']
    after=db.execute("""SELECT
        (SELECT md5(string_agg(md5(to_jsonb(f)::text),'' ORDER BY f.id)) FROM public.fridges f) AS fridges,
        (SELECT md5(string_agg(md5(to_jsonb(e)::text),'' ORDER BY e.recipe_id)) FROM public.recipe_embeddings e) AS embeddings,
        (SELECT count(*) FROM public.recipe_ingredient_mappings) AS mappings""").fetchone()
    assert before==after


def test_saved_exclusions_and_low_sodium_affect_coverage_candidates(db):
    tables, fid, uid = fixtures("계란,두부")
    add_recipe(tables, "계란 두부 볶음", ["fixture-0", "fixture-3"])
    add_recipe(tables, "고수 두부", ["fixture-3"])
    high = add_recipe(tables, "가나다 두부", ["fixture-3"])
    low = add_recipe(tables, "하나다 두부", ["fixture-3"])
    for row in tables["recipes"]:
        row["sodium_mg"] = 20 if row["id"] == low else 500
        if row["title"] == "고수 두부":
            row["ingredients_raw"] = "고 수, 두부"
    rows = execute(db, tables, fid, uid, rules={
        "exclusions": ["달걀", "고수"], "metric": "sodium_mg", "direction": 1,
    })["recipes"]
    assert [str(row["id"]) for row in rows] == [low, high]
