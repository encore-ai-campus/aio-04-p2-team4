"""Cooking records and inventory deductions must succeed together, once per request."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, timedelta
from unittest.mock import Mock
from uuid import uuid4
import os
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.fridge.router import api_router
from modules.fridge.store import DbStore
from shared.login_scope import login_scope


class CookingConnection:
    def __init__(self):
        self.rows=[dict(id=uuid4(),name='버섯',display_name='새송이버섯',amount=2,unit='개',
                        expiry=None,notes=None,storage_method='냉장보관')]
        self.activities=[]
        self.member=True
        self.recipe=True
        self.fail_activity=False
        self.memberships={'버섯':dict(id_count=1,in_recipe=True)}
        self.membership_calls=0
        self.membership_error=False

    def execute(self, query, params=()):
        q=' '.join(query.lower().split())
        one=None
        rows=[]
        if q.startswith('select f.id'):
            one={'id':params[0]} if self.member else None
        elif q.startswith('select title'):
            one={'title':'버섯볶음'} if self.recipe else None
        elif q.startswith('select metadata'):
            one=next((a for a in self.activities if a['metadata']['requestId']==params[2]),None)
        elif q.startswith('select id, name'):
            rows=deepcopy([r for r in self.rows if r['amount']>0])
        elif q.startswith('with input_names'):
            self.membership_calls+=1
            if self.membership_error:raise RuntimeError('Controlled mapping query failure')
            rows=[dict(input_name=name,**self.memberships.get(name,dict(id_count=0,in_recipe=False))) for name in params[0]]
        elif q.startswith('update aimeal_home.inventory'):
            next(r for r in self.rows if r['id']==params[1])['amount']=params[0]
        elif q.startswith('insert into public.activities'):
            if self.fail_activity:
                raise RuntimeError('Activity insert failed')
            self.activities.append({'type':'cook','label':params[2],'detail':params[3],
                                    'source':params[4],'metadata':params[7].obj})
        else:
            raise AssertionError(query)
        return Mock(fetchone=lambda:one,fetchall=lambda:rows)


@pytest.fixture
def cooking(monkeypatch):
    conn=CookingConnection()
    uid,fid=uuid4(),uuid4()
    @contextmanager
    def transaction(self):
        before=deepcopy((conn.rows,conn.activities))
        try:
            yield conn,str(fid)
        except BaseException:
            conn.rows,conn.activities=before
            raise
    monkeypatch.setattr(DbStore,'_conn',transaction)
    monkeypatch.setattr('modules.fridge.store.current_user_id',lambda:uid)
    monkeypatch.setattr('modules.fridge.router.enabled',lambda:True)
    monkeypatch.setattr('modules.fridge.router.store',lambda:DbStore())
    app=FastAPI()
    app.include_router(api_router)
    app.dependency_overrides[login_scope]=lambda:None
    with TestClient(app,raise_server_exceptions=False) as client:
        yield conn,client


def cook(client,recipe_id,request_id,amount=1):
    return client.post('/api/fridge/items/consume',params={'recipe_id':str(recipe_id),'request_id':str(request_id)},
                       json=[{'name':'새송이버섯','unit':'개','amount':amount}])


def test_success_records_cook_and_duplicate_request_does_not_consume_twice(cooking):
    conn,client=cooking
    recipe_id,request_id=uuid4(),uuid4()
    assert cook(client,recipe_id,request_id).status_code==200
    assert conn.rows[0]['amount']==1
    assert len(conn.activities)==1
    event=conn.activities[0]
    assert event['type']=='cook' and event['label']=='버섯볶음 조리 완료'
    assert event['metadata']['recipeId']==str(recipe_id)
    assert event['metadata']['usedIngredients']==[{'name':'새송이버섯','amount':1,'unit':'개'}]
    assert cook(client,recipe_id,request_id).status_code==200
    assert conn.rows[0]['amount']==1 and len(conn.activities)==1
    assert cook(client,recipe_id,request_id,amount=0.5).status_code==409


@pytest.mark.parametrize('condition,status',[('shortage',409),('expired',409),('no_recipe',404),('no_member',403),('log_failure',500)])
def test_failure_keeps_inventory_and_activity_unchanged(cooking,condition,status):
    conn,client=cooking
    if condition=='expired':
        conn.rows[0]['expiry']=date.today()-timedelta(days=1)
    conn.member=condition!='no_member'
    conn.recipe=condition!='no_recipe'
    conn.fail_activity=condition=='log_failure'
    response=cook(client,uuid4(),uuid4(),amount=3 if condition=='shortage' else 1)
    assert response.status_code==status
    assert conn.rows[0]['amount']==2
    assert conn.activities==[]


def test_recipe_request_requires_retry_identifier(cooking):
    conn,client=cooking
    response=client.post('/api/fridge/items/consume',params={'recipe_id':str(uuid4())},
                         json=[{'name':'새송이버섯','unit':'개','amount':1}])
    assert response.status_code==422
    assert conn.rows[0]['amount']==2 and not conn.activities


@pytest.mark.parametrize('mapping',[
    dict(id_count=0,in_recipe=False),dict(id_count=2,in_recipe=True),dict(id_count=1,in_recipe=False),
])
def test_unrecognized_ambiguous_and_unrelated_materials_never_deduct(cooking,mapping):
    conn,client=cooking;conn.memberships['버섯']=mapping
    assert cook(client,uuid4(),uuid4()).status_code==422
    assert conn.rows[0]['amount']==2 and conn.activities==[]


def test_mixed_valid_and_invalid_request_is_rejected_atomically(cooking):
    conn,client=cooking
    bad=dict(conn.rows[0],id=uuid4(),name='고구마',display_name='고구마',amount=5)
    conn.rows.append(bad);conn.memberships['고구마']=dict(id_count=1,in_recipe=False)
    response=client.post('/api/fridge/items/consume',params={'recipe_id':str(uuid4()),'request_id':str(uuid4())},
        json=[{'name':'새송이버섯','unit':'개','amount':1},{'name':'고구마','unit':'개','amount':1}])
    assert response.status_code==422
    assert [r['amount'] for r in conn.rows]==[2,5] and conn.activities==[]


@pytest.mark.parametrize('amount,status',[ (1,200),(3,409) ])
def test_same_display_name_never_uses_an_unrelated_earlier_lot(cooking,amount,status):
    conn,client=cooking
    conn.rows.append(dict(conn.rows[0],id=uuid4(),name='고구마',amount=99,expiry=date.today()+timedelta(days=1)))
    conn.memberships['고구마']=dict(id_count=1,in_recipe=False)
    assert cook(client,uuid4(),uuid4(),amount).status_code==status
    assert conn.rows[1]['amount']==99
    assert conn.rows[0]['amount']==(1 if status==200 else 2)
    assert len(conn.activities)==(1 if status==200 else 0)


def test_eligible_lots_keep_expiry_order_and_no_negative_stock(cooking):
    conn,client=cooking
    conn.rows[0]['amount']=1
    conn.rows.append(dict(conn.rows[0],id=uuid4(),amount=1,expiry=date.today()+timedelta(days=2)))
    assert cook(client,uuid4(),uuid4(),1.5).status_code==200
    assert conn.rows[1]['amount']==0 and conn.rows[0]['amount']==0.5
    assert all(r['amount']>=0 for r in conn.rows) and len(conn.activities)==1


def test_completed_retry_does_not_revalidate_or_deduct_after_mapping_changes(cooking):
    conn,client=cooking;rid,key=uuid4(),uuid4()
    assert cook(client,rid,key).status_code==200
    assert conn.membership_calls==1
    conn.memberships={}
    assert cook(client,rid,key).status_code==200
    assert conn.membership_calls==1 and conn.rows[0]['amount']==1 and len(conn.activities)==1


def test_candidate_ids_ignore_display_substrings_and_keep_explicit_pantry(cooking):
    conn,client=cooking
    conn.rows[0]['display_name']='상품 표시명'
    conn.rows.extend([
        dict(conn.rows[0],id=uuid4(),name='고구마',display_name='버섯향 고구마'),
        dict(conn.rows[0],id=uuid4(),name='소금',display_name='소금'),
        dict(conn.rows[0],id=uuid4(),name='없는이름',display_name='없는이름'),
        dict(conn.rows[0],id=uuid4(),name='모호한이름',display_name='모호한이름'),
        dict(conn.rows[0],id=uuid4(),expiry=(date.today()-timedelta(days=1)).isoformat()),
    ])
    conn.memberships.update({'고구마':dict(id_count=1,in_recipe=False),'소금':dict(id_count=1,in_recipe=True),
        '모호한이름':dict(id_count=2,in_recipe=True)})
    response=client.get('/api/fridge/items/cook-candidates',params={'recipe_id':str(uuid4())})
    assert response.status_code==200,response.text
    assert [r['name'] for r in response.json()]==['상품 표시명','소금']
    assert conn.membership_calls==1 and len(conn.activities)==0
    assert [r['amount'] for r in conn.rows]==[2]*6


@pytest.mark.parametrize('condition,status',[('no_member',403),('no_recipe',404),('query_error',500),('no_mapping',200)])
def test_candidate_errors_are_distinct_from_an_empty_result(cooking,condition,status):
    conn,client=cooking
    conn.member=condition!='no_member';conn.recipe=condition!='no_recipe'
    conn.membership_error=condition=='query_error'
    if condition=='no_mapping':conn.memberships={}
    response=client.get('/api/fridge/items/cook-candidates',params={'recipe_id':str(uuid4())})
    assert response.status_code==status
    if condition=='no_mapping':assert response.json()==[]
    assert conn.activities==[] and conn.rows[0]['amount']==2


def test_lookup_failure_rolls_back_and_no_database_cannot_bypass_membership(cooking,monkeypatch):
    conn,client=cooking;conn.membership_error=True
    assert cook(client,uuid4(),uuid4()).status_code==500
    assert conn.rows[0]['amount']==2 and conn.activities==[]
    monkeypatch.setattr('modules.fridge.router.enabled',lambda:False)
    assert cook(client,uuid4(),uuid4()).status_code==503
    assert client.get('/api/fridge/items/cook-candidates',params={'recipe_id':str(uuid4())}).status_code==503
    assert conn.rows[0]['amount']==2 and conn.activities==[]


@pytest.mark.skipif(os.getenv('AIMEAL_BROWSER_TESTS')!='1',reason='Opt-in browser check')
def test_cook_button_confirms_before_post_and_reuses_request_id_on_retry():
    playwright=pytest.importorskip('playwright.sync_api')
    recipe_id=str(uuid4())
    posts=[]
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page()
        def route(request):
            url=urlparse(request.request.url)
            if url.path=='/':
                request.fulfill(body='<html><body></body></html>',content_type='text/html')
            elif url.path=='/api/recipes/fridges':
                request.fulfill(json=[{'id':'test-fridge','selected':True}])
            elif url.path=='/api/home/session':
                request.fulfill(json={'user':{'id':'test-user'}})
            elif url.path=='/api/fridge/items/cook-candidates':
                assert parse_qs(url.query)['recipe_id']==[recipe_id]
                request.fulfill(json=[{'name':'새송이버섯','unit':'개','amount':2}])
            elif url.path=='/api/fridge/items/consume':
                posts.append((parse_qs(url.query),request.request.post_data_json))
                request.fulfill(status=500 if len(posts)==1 else 200,
                                json={'detail':'다시 시도해 주세요.'} if len(posts)==1 else [])
            else:
                request.abort()
        page.route('**/*',route)
        page.goto('http://localhost/')
        page.set_content('''<button id="cook-done"><span>조리완료</span></button><button id="add-shopping"></button>
            <p id="action-status"></p><dialog id="action-dialog"><h2 id="action-title"></h2><p id="action-help"></p>
            <div id="action-list"></div><p id="action-error" hidden></p>
            <button id="action-confirm"></button><button id="action-close">닫기</button></dialog>''')
        page.evaluate('''id => {
            window.current={recipe_id:id,title:'버섯볶음',ingredients_raw:'표고버섯 1개'};
            window.$=id=>document.getElementById(id);
            window.element=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text)e.textContent=text;return e;};
        }''',recipe_id)
        source=(Path(__file__).resolve().parents[1]/'modules/recipes/static/detail.js').read_text(encoding='utf-8')
        page.add_script_tag(content=source[source.index('const compact='):])
        page.get_by_role('button',name='조리완료').click()
        page.get_by_role('button',name='닫기').click()
        assert posts==[]
        page.get_by_role('button',name='조리완료').click()
        page.get_by_role('button',name='냉장고에서 빼기').click()
        page.wait_for_function("!document.querySelector('#action-error').hidden")
        page.get_by_role('button',name='냉장고에서 빼기').click()
        page.wait_for_function("!document.querySelector('#action-dialog').open")
        assert len(posts)==2 and posts[0]==posts[1]
        assert posts[0][0]['recipe_id']==[recipe_id]
        assert posts[0][0]['request_id'][0]
        assert page.locator('#cook-done').is_disabled()
        browser.close()
