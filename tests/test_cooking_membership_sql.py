"""Production cooking ID query over read-only PostgreSQL CTE fixtures."""
import os
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import pytest

from modules.fridge.cooking import MEMBERSHIP_SQL


@pytest.fixture
def db():
    url=os.getenv('AIMEAL_READONLY_TEST_DATABASE_URL')
    if not url:pytest.skip('Explicit read-only PostgreSQL test URL required')
    with psycopg.connect(url,row_factory=dict_row,connect_timeout=15) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        assert conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only']=='on'
        yield conn


def execute(conn,*,has_mapping=True):
    rid=str(uuid4())
    dictionary=[dict(name='달걀',ingredient_id='egg'),dict(name='소금',ingredient_id='salt'),
        dict(name='고구마',ingredient_id='sweet-potato'),dict(name='감자',ingredient_id='potato'),
        dict(name='키위',ingredient_id='kiwi'),dict(name='참다래',ingredient_id='hardy-kiwi')]
    aliases=[dict(alias='계란',ingredient_id='egg'),dict(alias='달걀',ingredient_id='egg'),
        dict(alias='애매한이름',ingredient_id='egg'),dict(alias='애매한이름',ingredient_id='sweet-potato')]
    mappings=[dict(recipe_id=rid,ingredient_id=id) for id in ('egg','egg','salt','kiwi')] if has_mapping else []
    prefix='''WITH recipe_ingredient_dictionary AS (
        SELECT * FROM jsonb_to_recordset(%s::jsonb) AS x(name text,ingredient_id text)
    ), recipe_ingredient_aliases AS (
        SELECT * FROM jsonb_to_recordset(%s::jsonb) AS x(alias text,ingredient_id text)
    ), recipe_ingredient_mappings AS (
        SELECT * FROM jsonb_to_recordset(%s::jsonb) AS x(recipe_id uuid,ingredient_id text)
    ), input_names AS ('''
    sql=MEMBERSHIP_SQL.replace('WITH input_names AS (',prefix)
    for table in ('recipe_ingredient_dictionary','recipe_ingredient_aliases','recipe_ingredient_mappings'):
        sql=sql.replace('public.'+table,table)
    names=['달걀','계란','소금','고구마','애매한이름','없는이름','키위','참다래']
    rows=conn.execute(sql,(Jsonb(dictionary),Jsonb(aliases),Jsonb(mappings),names,names,names,rid)).fetchall()
    return {row['input_name']:row for row in rows}


def test_exact_alias_id_and_duplicate_mapping_do_not_create_ambiguity(db):
    rows=execute(db)
    for name in ('달걀','계란','소금','키위'):
        assert rows[name]['id_count']==1 and rows[name]['in_recipe']
    assert rows['고구마']['id_count']==1 and not rows['고구마']['in_recipe']
    assert rows['없는이름']['id_count']==0 and not rows['없는이름']['in_recipe']
    assert rows['애매한이름']['id_count']==2 and rows['애매한이름']['in_recipe']
    # IDs, not a code-level equivalence assumption, decide membership.
    assert rows['참다래']['id_count']==1 and not rows['참다래']['in_recipe']


def test_recipe_without_mappings_does_not_match_any_stock(db):
    rows=execute(db,has_mapping=False)
    assert not any(row['in_recipe'] for row in rows.values())
