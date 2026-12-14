"""Production read query over isolated CTE rows; never writes database data."""
import json
from uuid import uuid4

from modules.recipes.availability import AVAILABILITY_SQL
from modules.recipes.config import EXCLUDED_PANTRY_NAMES
from modules.recipes.tests.test_standard_matching_sql import db, fixtures, add_recipe, TABLES


def query(db,tables,fid,uid,rid):
    sql=AVAILABILITY_SQL.lstrip()[len('WITH '):]
    prefix=[];parameters=[]
    for table,columns in TABLES.items():
        alias='fixture_'+table
        prefix.append(f'{alias} AS (SELECT * FROM jsonb_to_recordset(%s::jsonb) AS x({columns}))')
        parameters.append(json.dumps(tables[table],ensure_ascii=False))
        sql=sql.replace('public.'+table,alias)
    return db.execute('WITH '+','.join(prefix)+','+sql,
        (*parameters,fid,uid,list(EXCLUDED_PANTRY_NAMES),rid,rid)).fetchone()


def test_actual_owned_aliases_deduplication_pantry_and_missing(db):
    tables,fid,uid=fixtures('계란, 달걀, 계란')
    tables['recipe_ingredient_dictionary'].append({'ingredient_id':'salt','name':'소금'})
    tables['recipe_ingredient_aliases'].append({'alias':'솔트','ingredient_id':'salt'})
    rid=add_recipe(tables,'달걀 요리',['fixture-0','fixture-0','fixture-1','salt'])
    row=query(db,tables,fid,uid,rid)
    assert row['mapped_count']==3
    assert row['owned_ingredients']==['달걀']
    assert row['missing_ingredients']==['양파']
    assert query(db,tables,fid,str(uuid4()),rid) is None


def test_empty_stock_unavailable_stock_and_unmapped_recipe(db):
    tables,fid,uid=fixtures('달걀')
    tables['fridge_ingredients_current'][0]['is_available']=False
    rid=add_recipe(tables,'달걀 요리',['fixture-0'])
    row=query(db,tables,fid,uid,rid)
    assert row['owned_ingredients']==[] and row['missing_ingredients']==['달걀']
    rid=add_recipe(tables,'매핑 없음',[])
    row=query(db,tables,fid,uid,rid)
    assert row['mapped_count']==0
    assert row['owned_ingredients']==row['missing_ingredients']==[]
