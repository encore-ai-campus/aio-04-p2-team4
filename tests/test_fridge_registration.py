"""Direct registration API, transactional ledger and browser recovery checks.

The DB and browser transport are controlled; no live DB or model calls here.
"""
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from urllib.parse import urlparse

import pytest
from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient

from modules.fridge.router import api_router
from modules.fridge.store import DbStore
from shared.database import scoped
from shared.login_scope import login_scope


class Ledger:
    def __init__(self):
        self.rows=[];self.activities=[];self.operations={}
        self.lock=threading.RLock();self.calls=[];self.fail=None

    def execute(self,statement,params=()):
        self.calls.append(statement)
        row=None
        if statement.startswith('SELECT pg_advisory_xact_lock'):pass
        elif statement.startswith('SELECT signature,response'):
            row=self.operations.get(tuple(params))
        elif statement.startswith('insert into aimeal_home.inventory'):
            if self.fail=='stock':raise RuntimeError('Controlled stock failure')
            row=dict(id=uuid4(),name=params[1],display_name=params[2],amount=params[3],unit=params[4],expiry=params[5],notes=None,storage_method=params[6],fridge=params[0])
            self.rows.append(row)
        elif statement.startswith('INSERT INTO activities'):
            if self.fail=='activity':raise RuntimeError('Controlled activity failure')
            self.activities.append(params)
        elif statement.startswith('INSERT INTO public.operations'):
            if self.fail=='operation':raise RuntimeError('Controlled operation failure')
            key=tuple(params[:2]);assert key not in self.operations
            self.operations[key]=dict(signature=params[2],response=params[3])
        else:raise AssertionError(statement)
        return SimpleNamespace(fetchone=lambda:deepcopy(row),rowcount=1)


@pytest.fixture
def api(monkeypatch):
    ledger=Ledger();context=SimpleNamespace(uid=str(uuid4()),fid=str(uuid4()),allowed=True)
    @contextmanager
    def connection(self):
        with ledger.lock:
            before=deepcopy((ledger.rows,ledger.activities,ledger.operations))
            try:yield ledger,context.fid
            except BaseException:
                ledger.rows,ledger.activities,ledger.operations=before
                raise
    async def scope():
        if not context.allowed:raise HTTPException(403,'접근 권한 없음')
        with scoped(context.uid,context.fid):yield
    monkeypatch.setattr(DbStore,'_conn',connection)
    monkeypatch.setattr('modules.fridge.router.store',lambda:DbStore())
    monkeypatch.setattr('shared.database.pool',lambda *a,**k:pytest.fail('Live DB forbidden'))
    app=FastAPI();app.include_router(api_router);app.dependency_overrides[login_scope]=scope
    with TestClient(app,raise_server_exceptions=False) as client:
        yield SimpleNamespace(client=client,app=app,ledger=ledger,context=context)


ITEM={'name':'사과','amount':2,'unit':'개'}
KEY='direct-test-key-1'


def post(api,items=None,key=KEY,batch=False):
    body=items if items is not None else ([ITEM,dict(ITEM,name='양파')] if batch else ITEM)
    return api.client.post('/api/fridge/items'+('/batch' if batch else ''),json=body,
                           headers={} if key is None else {'Idempotency-Key':key})


@pytest.mark.parametrize('batch',[False,True])
def test_same_key_returns_original_response_without_extra_writes(api,batch):
    first=post(api,batch=batch);assert first.status_code==201,first.text
    count=2 if batch else 1
    # A replay is a snapshot of the original result, not today's edited stock.
    api.ledger.rows[0]['amount']=99
    assert post(api,batch=batch).content==first.content
    assert len(api.ledger.rows)==len(api.ledger.activities)==count
    assert len(api.ledger.operations)==1
    assert 'SELECT pg_advisory_xact_lock' in api.ledger.calls[0]


def test_changed_body_fridge_or_endpoint_is_conflict_and_new_key_is_new_action(api):
    assert post(api).status_code==201
    assert post(api,dict(ITEM,amount=3)).status_code==409
    assert post(api,batch=True).status_code==409
    api.context.fid=str(uuid4())
    assert post(api).status_code==409
    assert len(api.ledger.rows)==len(api.ledger.activities)==len(api.ledger.operations)==1
    assert post(api,key='another-explicit-action').status_code==201
    assert len(api.ledger.rows)==2


def test_same_key_is_separate_for_authenticated_users_and_denied_request_never_reads_cache(api):
    assert post(api).status_code==201
    api.context.uid=str(uuid4())
    assert post(api).status_code==201
    assert len(api.ledger.rows)==len(api.ledger.operations)==2
    before=len(api.ledger.calls);api.context.allowed=False
    assert post(api).status_code==403
    assert len(api.ledger.calls)==before


@pytest.mark.parametrize('failure',['stock','activity','operation'])
def test_every_stage_rolls_back_and_same_key_can_retry(api,failure):
    api.ledger.fail=failure
    assert post(api,batch=True).status_code==500
    assert api.ledger.rows==api.ledger.activities==[] and api.ledger.operations=={}
    api.ledger.fail=None
    first=post(api,batch=True)
    assert first.status_code==201
    assert post(api,batch=True).content==first.content
    assert len(api.ledger.rows)==len(api.ledger.activities)==2 and len(api.ledger.operations)==1


def test_no_header_preserves_legacy_and_invalid_header_does_not_write(api):
    assert post(api,key=None).status_code==201
    assert post(api,key=None).status_code==201
    assert len(api.ledger.rows)==2 and api.ledger.operations=={}
    before=len(api.ledger.calls)
    for key in ('short','space in key','x'*121):assert post(api,key=key).status_code==422
    assert len(api.ledger.calls)==before


def test_concurrent_api_requests_create_one_stock_activity_and_operation(api):
    def submit(_):
        with TestClient(api.app,raise_server_exceptions=False) as client:
            return client.post('/api/fridge/items',json=ITEM,headers={'Idempotency-Key':KEY})
    with ThreadPoolExecutor(max_workers=4) as executor:results=list(executor.map(submit,range(4)))
    assert all(result.status_code==201 for result in results)
    assert len({result.content for result in results})==1
    assert len(api.ledger.rows)==len(api.ledger.activities)==len(api.ledger.operations)==1


def test_defaults_and_whitespace_are_canonicalized(api):
    first=post(api,dict(ITEM,name=' 사과 ',amount=2.0))
    assert first.status_code==201
    assert post(api,dict(ITEM,storage_method='refrigerated',group=None,expires_on=None,ingredient_name=None)).content==first.content


@pytest.fixture
def ui(api):
    if os.getenv('AIMEAL_BROWSER_TESTS')!='1':pytest.skip('Opt-in browser check')
    playwright=pytest.importorskip('playwright.sync_api')
    root=Path(__file__).resolve().parents[1]
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page()
        env=SimpleNamespace(page=page,posts=[],lose=True,deny=False,errors=[])
        def route(request):
            incoming=request.request;path=urlparse(incoming.url).path
            if path=='/':request.fulfill(body='<html><body><div id="panel-body"></div></body></html>',content_type='text/html')
            elif path=='/api/home/session':request.fulfill(json={'user':{'id':api.context.uid}})
            elif path=='/api/recipes/fridges':request.fulfill(json=[{'id':api.context.fid,'selected':True}])
            elif path in ('/api/fridge/items','/api/fridge/items/batch'):
                if incoming.method!='POST':request.abort();return
                body=incoming.post_data_json;key=incoming.headers.get('idempotency-key')
                env.posts.append((path,key,body))
                if env.deny:request.fulfill(status=401,json={'detail':'로그인이 필요해요.'});return
                response=api.client.post(path,json=body,headers={'Idempotency-Key':key})
                if env.lose:env.lose=False;request.abort('failed')
                else:request.fulfill(status=response.status_code,body=response.content,content_type='application/json')
            else:request.abort()
        page.route('**/*',route);page.on('pageerror',lambda error:env.errors.append(str(error)))
        def install():
            page.add_script_tag(content='''const panelBody=document.querySelector('#panel-body');
              const state={inventory:[]};const statusLine='<p class="status"></p>';
              const extraIcons={'fridge/add':''};const icon=()=>'';
              const escapeText=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
              function showPanel(title,html){panelBody.innerHTML=html;}
              function addActivity(){}function saveState(){}
              function navigate(){panelBody.innerHTML='<p class="status">완료</p>';}
            ''')
            page.add_script_tag(content=(root/'modules/fridge/registration.js').read_text(encoding='utf-8'))
            page.add_script_tag(content=(root/'modules/fridge/routes/fridge.js').read_text(encoding='utf-8'))
            page.evaluate('fridgeRoute.renderRegistration()')
            page.wait_for_function("!document.querySelector('[type=submit]').disabled")
        page.goto('http://localhost/');install();env.install=install
        yield env
        browser.close()


def test_browser_lost_response_reload_restores_original_key_and_form(api,ui):
    page=ui.page
    page.locator('[name=name]').fill('사과')
    page.locator('[name=amount]').fill('2')
    page.locator('[type=submit]').click()
    page.wait_for_function("!document.querySelector('[type=submit]').disabled")
    assert len(api.ledger.rows)==len(api.ledger.operations)==len(ui.posts)==1
    page.reload();ui.install()
    assert page.locator('[name=name]').input_value()=='사과'
    assert page.locator('[name=amount]').input_value()=='2'
    assert '이전 등록' in page.locator('.status').inner_text()
    assert len(ui.posts)==1  # Restoration never executes a write.
    page.locator('[type=submit]').click()
    page.wait_for_function("document.querySelector('.status').textContent.includes('등록이 완료')")
    assert ui.posts[0]==ui.posts[1]
    assert len(api.ledger.rows)==len(api.ledger.activities)==len(api.ledger.operations)==1
    assert not ui.errors


def test_browser_duplicate_calls_share_one_request_and_unknown_outcome_does_not_allow_new_content(api,ui):
    page=ui.page
    result=page.evaluate('''async () => {
      const item={name:'사과',amount:2,unit:'개'};
      const first=fridgeRegistration.register([item]);
      const second=fridgeRegistration.register([item]);
      return {same:first===second,states:(await Promise.allSettled([first,second])).map(r=>r.status)};
    }''')
    assert result=={'same':True,'states':['rejected','rejected']}
    assert len(ui.posts)==len(api.ledger.rows)==1
    message=page.evaluate("async () => {try{await fridgeRegistration.register([{name:'양파',amount:3,unit:'개'}]);}catch(e){return e.message;}}")
    assert '이전 등록' in message and len(ui.posts)==1
    assert len(api.ledger.activities)==len(api.ledger.operations)==1


def test_browser_401_after_uncertain_commit_preserves_key_for_login_retry(api,ui):
    page=ui.page
    call="""async () => {try {await fridgeRegistration.register([{name:'사과',amount:2,unit:'개'}]);return 'ok';}catch(e){return 'error';}}"""
    assert page.evaluate(call)=='error'
    ui.deny=True
    assert page.evaluate(call)=='error'
    ui.deny=False
    assert page.evaluate(call)=='ok'
    assert len(ui.posts)==3 and len({p[1] for p in ui.posts})==1
    assert len(api.ledger.rows)==len(api.ledger.activities)==len(api.ledger.operations)==1


def test_browser_double_submit_event_is_one_request(api,ui):
    page=ui.page
    page.locator('[name=name]').fill('사과')
    page.evaluate("""() => {
      const form=document.querySelector('form');
      form.dispatchEvent(new SubmitEvent('submit',{bubbles:true,cancelable:true}));
      form.dispatchEvent(new SubmitEvent('submit',{bubbles:true,cancelable:true}));
    }""")
    page.wait_for_function("!document.querySelector('[type=submit]').disabled")
    assert len(ui.posts)==len(api.ledger.rows)==len(api.ledger.operations)==1


def test_pending_form_is_scoped_to_authenticated_account(api,ui):
    page=ui.page
    page.locator('[name=name]').fill('사과');page.locator('[type=submit]').click()
    page.wait_for_function("!document.querySelector('[type=submit]').disabled")
    original=api.context.uid;api.context.uid=str(uuid4())
    page.reload();ui.install()
    assert page.locator('[name=name]').input_value()==''
    assert len(ui.posts)==1
    api.context.uid=original
    page.reload();ui.install()
    assert page.locator('[name=name]').input_value()=='사과'
    assert len(ui.posts)==1
