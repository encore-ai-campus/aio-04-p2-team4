"""Real FastAPI/services with isolated SQLite adapter or in-memory repositories.

These are controlled connection tests, not evidence of Supabase writes/OCR/LLM.
The SQL adapter exists only in this test, never in production.
"""
import json
import sqlite3
import os
from pathlib import Path
from urllib.parse import urlparse
from contextlib import nullcontext
from contextlib import contextmanager
from copy import deepcopy
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from modules.agent.entrypoints import read_intents,home_read_answer
from modules.home.router import router as home_router
from modules.activity.router import router as activity_router
from shared.home_activity import dependencies
from shared.home_activity.common import Problem,now
from shared.home_activity.postgres import Row


class TestDB:
    __test__=False
    def __init__(self):
        self.raw=sqlite3.connect(':memory:',isolation_level=None,check_same_thread=False)
        self.raw.row_factory=lambda cursor,row:Row(zip((c[0] for c in cursor.description),row))
        self.raw.create_function('now',0,now)
        self.connection=SimpleNamespace(pipeline=nullcontext)
        self.fail_activity=False
        self.raw.executescript('''
          CREATE TABLE users(id TEXT PRIMARY KEY,name TEXT);
          CREATE TABLE members(fridge_id TEXT,user_id TEXT,role TEXT);
          CREATE TABLE conversations(id INTEGER PRIMARY KEY,user_id TEXT,fridge_id TEXT,title TEXT,created_at TEXT,updated_at TEXT);
          CREATE TABLE messages(id INTEGER PRIMARY KEY,user_id TEXT,fridge_id TEXT,conversation_id INTEGER,role TEXT,content TEXT,created_at TEXT);
          CREATE TABLE inventory(id INTEGER PRIMARY KEY,fridge_id TEXT,name TEXT,display_name TEXT,amount REAL,unit TEXT,category TEXT,expiry TEXT,created_at TEXT,created_by TEXT,updated_by TEXT,updated_at TEXT);
          CREATE TABLE activities(id INTEGER PRIMARY KEY,fridge_id TEXT,actor_id TEXT,type TEXT,label TEXT,detail TEXT,source TEXT,occurred_at TEXT,created_at TEXT,metadata TEXT);
          CREATE TABLE chat_inventory_actions(id TEXT PRIMARY KEY,user_id TEXT,fridge_id TEXT,conversation_id INTEGER,items TEXT,status TEXT,result TEXT,created_at TEXT);
          CREATE TABLE operations(user_id TEXT,key TEXT,signature TEXT,response TEXT,PRIMARY KEY(user_id,key));
          CREATE TABLE uploads(id TEXT PRIMARY KEY,user_id TEXT,imported INTEGER);
          CREATE TABLE consumptions(id INTEGER PRIMARY KEY,fridge_id TEXT,actor_id TEXT,name TEXT,amount REAL,unit TEXT,at TEXT);
          CREATE TABLE chat_requests(user_id TEXT,fridge_id TEXT,request_id TEXT,signature TEXT,conversation_id INTEGER,assistant_message_id INTEGER,result TEXT);
        ''')

    def execute(self,statement,params=()):
        if self.fail_activity and statement.startswith('INSERT INTO activities'):
            raise RuntimeError('Controlled activity failure')
        values=tuple(json.dumps(p.obj,ensure_ascii=False) if hasattr(p,'obj') else p for p in params)
        cursor=self.raw.execute(statement.replace('%s','?'),values)
        class Result:
            inserted_id=cursor.lastrowid
            rowcount=cursor.rowcount
            def fetchone(self):return cursor.fetchone()
            def fetchall(self):return cursor.fetchall()
            def __iter__(self):return iter(cursor)
        return Result()

    def count(self,table):return self.execute('SELECT count(*) FROM '+table).fetchone()[0]
    def set_actor(self,uid):pass


@pytest.fixture
def home(monkeypatch):
    db=TestDB();uid,fid=str(uuid4()),str(uuid4())
    db.execute('INSERT INTO users VALUES(%s,%s)',(uid,'시험 사용자'))
    db.execute('INSERT INTO members VALUES(%s,%s,%s)',(fid,uid,'owner'))
    app=FastAPI();app.include_router(home_router);app.include_router(activity_router)
    app.dependency_overrides[dependencies.get_db]=lambda:db
    app.dependency_overrides[dependencies.get_current_user]=lambda:dependencies.CurrentUser(uid)
    @app.exception_handler(Problem)
    async def error(_,problem):return JSONResponse({'error':{'code':problem.code,'message':problem.message}},status_code=problem.status)
    app.state.home_recipe_provider=lambda *a,**k:[]
    monkeypatch.setattr('shared.llm.enabled',lambda:False)
    monkeypatch.setattr('shared.database.pool',lambda *a,**k:pytest.fail('Unexpected live DB connection'))
    monkeypatch.setattr('shared.llm.ask_json',lambda *a,**k:pytest.fail('No paid model'))
    monkeypatch.setattr('shared.llm._post',lambda *a,**k:pytest.fail('No paid model transport'))
    monkeypatch.setattr('modules.agent.entrypoints._inventory_read',lambda *_:[dict(r,id=str(r['id'])) for r in db.execute('SELECT id,name,amount,unit FROM inventory WHERE fridge_id=%s',(fid,))])
    client=TestClient(app,raise_server_exceptions=False)
    yield SimpleNamespace(db=db,uid=uid,fid=fid,client=client)
    client.close();db.raw.close()


def chat(home,message,cid=None):
    response=home.client.post(f'/api/home/fridges/{home.fid}/chat',json={'message':message,**({'conversationId':cid} if cid else {})})
    assert response.status_code==200,response.text
    return response.json()


def choose(home,answer,body):
    return home.client.post(f'/api/home/fridges/{home.fid}/conversations/{answer["conversationId"]}/inventory-actions/{answer["inventoryAction"]["id"]}',json=body)


@pytest.mark.parametrize('message',[
    '냉장고 우유 수량 확인하고 1개 줄여줘',
    '냉장고에 뭐 있는지 보고 우유 버려줘',
    '냉장고 우유 얼마나 남았는지 확인하고 빼줘',
])
def test_existing_write_vocabulary_never_enters_read_agent(message):
    assert read_intents(message)==()
    # Must not query old recipe questions before the legacy write handler.
    handler=SimpleNamespace(db=None)
    assert home_read_answer(handler,message,1) is None


def test_chat_missing_quantity_expiry_registration_activity_and_duplicate_click(home):
    answer=chat(home,'달걀 등록해줘')
    assert answer['inventoryAction']['status']=='needs_quantity'
    assert '정보 확인' not in answer['text']
    assert answer['inventoryAction']['clarificationCount']==1
    assert home.db.count('inventory')==home.db.count('activities')==0
    answer=chat(home,'2개',answer['conversationId'])
    assert answer['inventoryAction']['status']=='pending'
    assert '정보 확인' not in answer['text']
    assert answer['text'].startswith('소비기한은 어떻게 하시겠어요?')
    assert answer['inventoryAction']['clarificationCount']==2
    result=choose(home,answer,{'choice':'none','revision':answer['inventoryAction']['revision']})
    assert result.status_code==200,result.text
    assert result.json()['inventoryChanged']
    again=choose(home,answer,{'choice':'none','revision':answer['inventoryAction']['revision']})
    assert again.status_code==200,again.text
    assert home.db.count('inventory')==home.db.count('activities')==1
    item=home.db.execute('SELECT * FROM inventory').fetchone()
    assert (item['name'],item['amount'],item['unit'])==('달걀',2,'개')
    assert home.db.execute('SELECT type FROM activities').fetchone()['type']=='register'
    answer=chat(home,'냉장고 목록 보여줘',answer['conversationId'])
    assert '달걀' in answer['text'] and '2개' in answer['text']


def test_multiple_ingredients_quantity_question_and_followup(home):
    answer=chat(home,'양배추 등록해줘, 마늘 등록해줘')
    assert answer['inventoryAction']['status']=='needs_quantity'
    assert answer['text']=='식재료들의 수량과 단위를 알려주세요!'
    followup=chat(home,'양배추 2개, 마늘 1개',answer['conversationId'])
    assert followup['inventoryAction']['status']=='pending'
    assert home.db.count('inventory')==0


def test_chat_expiry_selection_confirmation_format(home):
    answer=chat(home,'고추장 1개 등록해줘')
    assert answer['inventoryAction']['status']=='pending'
    result=choose(home,answer,{'choice':'date','expiry':'2027-01-03','revision':answer['inventoryAction']['revision']})
    assert result.status_code==200,result.text
    assert result.json()['text']=='내 냉장고에 저장했어요!\n고추장의 소비기한은 2027년 01월 03일까지예요!'


def test_multiple_registered_items_share_one_confirmation_heading(home):
    answer=chat(home,'치즈 1개 등록해줘, 밀가루 1개 등록해줘')
    for _ in range(2):
        if answer['inventoryAction']['status']=='completed': break
        result=choose(home,answer,{'choice':'date','expiry':'2027-01-03','revision':answer['inventoryAction']['revision']})
        assert result.status_code==200,result.text
        answer=result.json()
    assert answer['inventoryAction']['status']=='completed'
    assert answer['text']=='내 냉장고에 저장했어요!\n치즈의 소비기한은 2027년 01월 03일까지예요!\n밀가루의 소비기한은 2027년 01월 03일까지예요!'
    assert home.db.count('inventory')==home.db.count('activities')==2


def test_chat_delete_requires_confirmation_cancel_and_update_followup(home):
    first=chat(home,'달걀 5개 소비기한 미등록으로 등록해줘')
    assert first['inventoryChanged']
    prompt=chat(home,'달걀 수량 수정해줘',first['conversationId'])
    assert prompt['inventoryAction']['status']=='needs_amount'
    updated=chat(home,'3개',first['conversationId'])
    assert updated['inventoryChanged']
    assert home.db.execute('SELECT amount FROM inventory').fetchone()[0]==3
    prompt=chat(home,'달걀 삭제해줘',first['conversationId'])
    assert prompt['inventoryAction']['status']=='confirm_delete'
    assert home.db.count('inventory')==1
    cancelled=choose(home,prompt,{'choice':'cancel','revision':prompt['inventoryAction']['revision']})
    assert cancelled.status_code==200 and home.db.count('inventory')==1
    prompt=chat(home,'달걀 삭제해줘',first['conversationId'])
    deleted=choose(home,prompt,{'choice':'confirm','revision':prompt['inventoryAction']['revision']})
    assert deleted.status_code==200 and home.db.count('inventory')==0
    assert home.db.execute("SELECT count(*) FROM activities WHERE type='discard'").fetchone()[0]==1
    assert choose(home,prompt,{'choice':'confirm','revision':prompt['inventoryAction']['revision']}).status_code==200
    assert home.db.execute("SELECT count(*) FROM activities WHERE type='discard'").fetchone()[0]==1


def test_photo_registers_once_and_failure_rolls_back(home):
    path=f'/api/home/fridges/{home.fid}/ingredients/import'
    body={'items':[{'name':'사과','amount':2,'unit':'개'}]}
    response=home.client.post(path,json=body,headers={'Idempotency-Key':'photo-test-1'})
    assert response.status_code==200,response.text
    assert home.client.post(path,json=body,headers={'Idempotency-Key':'photo-test-1'}).json()==response.json()
    assert home.db.count('inventory')==home.db.count('activities')==1
    home.db.fail_activity=True
    assert home.client.post(path,json=body,headers={'Idempotency-Key':'photo-test-2'}).status_code==500
    assert home.db.count('inventory')==home.db.count('activities')==1


def test_chat_failed_activity_is_not_success_and_other_fridge_is_forbidden(home):
    home.db.fail_activity=True
    response=home.client.post(f'/api/home/fridges/{home.fid}/chat',json={'message':'달걀 2개 소비기한 미등록으로 등록해줘'})
    assert response.status_code==500
    assert home.db.count('inventory')==home.db.count('activities')==home.db.count('messages')==0
    response=home.client.post(f'/api/home/fridges/{uuid4()}/chat',json={'message':'달걀 등록해줘'})
    assert response.status_code==403


def test_chat_general_conversation_does_not_create_actions(home):
    answer=chat(home,'안녕! 고마워')
    assert 'inventoryAction' not in answer and home.db.count('chat_inventory_actions')==0
    assert home.db.count('inventory')==home.db.count('activities')==0


def test_multiple_stock_targets_select_one_then_confirm(home):
    first=chat(home,'달걀 2개 소비기한 미등록으로 등록해줘')
    chat(home,'달걀 4개 소비기한 미등록으로 등록해줘',first['conversationId'])
    prompt=chat(home,'달걀 삭제해줘',first['conversationId'])
    assert prompt['inventoryAction']['status']=='needs_target'
    target=prompt['inventoryAction']['targets'][0]
    selected=choose(home,prompt,{'choice':'target','inventoryId':target['id'],'revision':prompt['inventoryAction']['revision']})
    assert selected.status_code==200,selected.text
    prompt=selected.json()
    assert prompt['inventoryAction']['status']=='confirm_delete'
    assert home.db.count('inventory')==2
    result=choose(home,prompt,{'choice':'confirm','revision':prompt['inventoryAction']['revision']})
    assert result.status_code==200 and home.db.count('inventory')==1


def test_real_sse_endpoint_commits_once_and_replays_without_new_write(home,monkeypatch):
    from modules.home import router as routes
    from modules.home.transport import SSEBridge
    monkeypatch.setattr(routes,'SSEBridge',lambda request,uid,fid,body:SSEBridge(request,uid,fid,body,db_factory=lambda:nullcontext(home.db)))
    request_id=str(uuid4())
    body={'requestId':request_id,'message':'달걀 2개 소비기한 미등록으로 등록해줘'}
    path=f'/api/home/fridges/{home.fid}/chat/stream'
    response=home.client.post(path,json=body)
    assert response.status_code==200,response.text
    assert response.text.index('event: meta')<response.text.index('event: done')
    assert 'completed' in response.text and 'inventoryChanged' in response.text
    assert home.db.count('inventory')==home.db.count('activities')==1
    saved=home.db.count('messages')
    replay=home.client.post(path,json=body)
    assert replay.status_code==200 and 'event: done' in replay.text
    assert home.db.count('messages')==saved and home.db.count('inventory')==home.db.count('activities')==1


@pytest.fixture
def commerce(monkeypatch):
    import importlib
    from shared.login_scope import login_scope
    from modules.budget.repository import InMemoryBudgetRepository
    from modules.shopping.repository import InMemoryShoppingRepository
    from modules.receipt.repository import InMemoryReceiptRepository
    from modules.receipt.service import ReceiptService
    from modules.budget.service import service as budget
    from modules.shopping.service import service as shopping
    receipt_routes=importlib.import_module('modules.receipt.router')
    shopping_routes=importlib.import_module('modules.shopping.router')
    budget_routes=importlib.import_module('modules.budget.router')
    monkeypatch.setattr('shared.database.enabled',lambda:False)
    monkeypatch.setattr('modules.shopping.sites.enabled',lambda:False)
    monkeypatch.setattr('shared.llm.enabled',lambda:False)
    monkeypatch.setattr('modules.shopping.sites.sites.exists',lambda _:True)
    monkeypatch.setattr('shared.database.pool',lambda *a,**k:pytest.fail('Unexpected live DB connection'))
    monkeypatch.setattr('modules.receipt.fridge_names.canonical_names',lambda names:{name:name for name in names if name in ('달걀','양파','우유')})
    monkeypatch.setattr(budget,'repo',InMemoryBudgetRepository())
    monkeypatch.setattr('modules.budget.reporting.repository',budget.repo)
    monkeypatch.setattr(shopping,'repo',InMemoryShoppingRepository())
    receipt=ReceiptService(InMemoryReceiptRepository())
    monkeypatch.setattr('modules.receipt.repository.repository',receipt.repo)
    monkeypatch.setattr(receipt_routes,'service',receipt)
    app=FastAPI()
    for router in (receipt_routes.router,shopping_routes.router,budget_routes.router):app.include_router(router)
    app.dependency_overrides[login_scope]=lambda:None
    client=TestClient(app)
    yield SimpleNamespace(client=client,receipt=receipt,budget=budget,shopping=shopping)
    client.close()


def receipt_draft(commerce):
    response=commerce.client.post('/api/receipt/receipts',json={
        'store_raw':'테스트마트 강남점','purchased_on':'2026-12-12','paid_total':9000,
        'lines':[{'raw_name':'달걀','standard_name':'달걀','quantity':2,'unit':'개','line_amount':10000,'link_mode':'none'},
                 {'raw_name':'할인','kind':'discount','line_amount':-1000}]})
    assert response.status_code==201,response.text
    return response.json()['receipt']['id']


def test_receipt_confirm_purchase_budget_calendar_and_retry_are_connected(commerce):
    client=commerce.client
    rid=receipt_draft(commerce)
    assert client.get('/api/shopping/purchases?month=2026-12').json()['count']==0
    assert commerce.budget.summary('2026-12').spent==0
    result=client.post(f'/api/receipt/receipts/{rid}/confirm',json={'request_id':'test-confirm-1'})
    assert result.status_code==200,result.text
    assert result.json()['created']
    assert client.post(f'/api/receipt/receipts/{rid}/confirm',json={'request_id':'test-confirm-2'}).json()['created'] is False
    history=client.get('/api/shopping/purchases?month=2026-12').json()
    assert history['count']==1 and history['items'][0]['receipt_id']==rid
    assert history['items'][0]['site']=='테스트마트 강남점'
    assert commerce.budget.repo.get_expense(history['items'][0]['id']).site==''
    assert history['items'][0]['spent_on']=='2026-12-12' and history['items'][0]['amount'] is None
    expenses=client.get('/api/budget/expenses?month=2026-12').json()
    counted=[e for e in expenses['items'] if e['counted']]
    assert all(e['site']=='테스트마트 강남점' for e in expenses['items'] if e['receipt_id']==rid)
    assert len(counted)==1 and counted[0]['amount']==9000 and counted[0]['spent_on']=='2026-12-12'
    summary=commerce.budget.summary('2026-12')
    assert summary.spent==9000 and summary.remaining==summary.budget-9000


def test_explicit_shopping_add_with_list_word_works_without_llm(home,commerce):
    answer=chat(home,'장보기 목록에 마요네즈 한 병 추가해줘')
    item=commerce.shopping.list_items().items[0]
    assert (item.name,item.planned_qty,item.unit)==('마요네즈',1,'병')
    assert answer['interpretation']['source']=='rule'
    assert answer['interpretation']['effectiveIntent']=='add'


def test_wrong_llm_list_choice_corrected_but_confirmation_kept(home,commerce,monkeypatch):
    monkeypatch.setattr('shared.llm.enabled',lambda:True)
    monkeypatch.setattr('modules.shopping.llm_parser.choose_tool',lambda *a,**k:('list_to_buy',{'item':'마요네즈'}))
    answer=chat(home,'장보기 목록에 마요네즈 한 병 추가해줘')
    assert answer['domainAction']['status']=='pending'
    assert commerce.shopping.list_items().items==[]
    assert answer['interpretation']=={'source':'llm','selectedIntent':'query','effectiveIntent':'add','policy':'explicit_add'}
    path=f'/api/home/fridges/{home.fid}/conversations/{answer["conversationId"]}/domain-actions/{answer["domainAction"]["id"]}'
    assert home.client.post(path,json={'choice':'confirm'}).status_code==200
    item=commerce.shopping.list_items().items[0]
    assert (item.name,item.planned_qty,item.unit)==('마요네즈',1,'병')


@pytest.mark.parametrize('selection',[
    ('spending_report',{'period':'month','focus':'forecast'}),
    ('record_expense',{'title':'잘못된 기록','amount':1000}),
])
def test_balance_question_cannot_become_forecast_or_write(home,commerce,monkeypatch,selection):
    from modules.budget.schemas import ExpenseCreate
    commerce.budget.add_manual(ExpenseCreate(item_name='기존 식비',amount=91410,spent_on=date.today()))
    monkeypatch.setattr('shared.llm.enabled',lambda:True)
    monkeypatch.setattr('modules.budget.llm_agent.choose_tool',lambda *a,**k:selection)
    answer=chat(home,'이번 달 식비 얼마나 남았어?')
    assert '308,590원' in answer['text'] and '같은 속도' not in answer['text']
    assert answer['report']['remaining']==308590
    assert answer['interpretation']['source']=='llm'
    assert answer['interpretation']['effectiveFocus']=='balance'
    assert 'domainAction' not in answer
    assert len(commerce.budget.repo.list_all_expenses())==1


def test_explicit_forecast_request_still_works(home,commerce,monkeypatch):
    monkeypatch.setattr('shared.llm.enabled',lambda:True)
    monkeypatch.setattr('modules.budget.llm_agent.choose_tool',lambda *a,**k:('spending_report',{'focus':'forecast'}))
    answer=chat(home,'이대로 식비를 쓰면 월말에 얼마 남을까?')
    assert '같은 속도' in answer['text']
    assert answer['interpretation']['effectiveFocus']=='forecast'


def test_unified_home_shopping_and_followup_use_existing_service(home,commerce):
    answer=chat(home,'장보기에 두부 2모 추가해줘')
    assert answer['commerceDomain']=='shopping'
    items=commerce.shopping.list_items().items
    assert len(items)==1 and items[0].name=='두부' and items[0].planned_qty==2,answer
    answer=chat(home,'그거 1모로 수정해줘',answer['conversationId'])
    assert commerce.shopping.get_item(items[0].id).planned_qty==1
    history=home.client.get(f'/api/home/fridges/{home.fid}/chat?conversationId={answer["conversationId"]}').json()
    assert len(history['items'])==4


def test_unified_budget_confirmation_survives_memory_loss_and_replays(home,commerce,monkeypatch):
    from modules.budget import agent
    answer=chat(home,'오늘 점심으로 12000원 썼어')
    assert 'domainAction' in answer,answer
    action=answer['domainAction']
    assert action['status']=='pending' and commerce.budget.summary('2026-12').spent==0
    monkeypatch.setattr(agent,'_pending',{})
    path=f'/api/home/fridges/{home.fid}/conversations/{answer["conversationId"]}/domain-actions/{action["id"]}'
    result=home.client.post(path,json={'choice':'confirm'})
    assert result.status_code==200,result.text
    assert result.json()['commerceChanged']
    assert home.client.post(path,json={'choice':'confirm'}).status_code==200
    assert len(commerce.budget.repo.list_all_expenses())==1
    assert commerce.budget.repo.list_all_expenses()[0].amount==12000
    assert home.db.count('messages')==4
    change=chat(home,'그거 15000원으로 수정해줘',answer['conversationId'])
    assert change['domainAction']['proposal']['expense_id']==commerce.budget.repo.list_all_expenses()[0].id
    update=path.rsplit('/',1)[0]+'/'+change['domainAction']['id']
    assert home.client.post(update,json={'choice':'confirm'}).status_code==200
    assert len(commerce.budget.repo.list_all_expenses())==1
    assert commerce.budget.repo.list_all_expenses()[0].amount==15000


def test_unified_budget_cancel_and_wrong_conversation(home,commerce):
    answer=chat(home,'오늘 점심으로 12000원 썼어')
    assert 'domainAction' in answer,answer
    action=answer['domainAction']
    other=home.client.post(f'/api/home/fridges/{home.fid}/conversations',json={}).json()['id']
    path=f'/api/home/fridges/{home.fid}/conversations/{other}/domain-actions/{action["id"]}'
    assert home.client.post(path,json={'choice':'confirm'}).status_code==404
    path=f'/api/home/fridges/{home.fid}/conversations/{answer["conversationId"]}/domain-actions/{action["id"]}'
    assert home.client.post(path,json={'choice':'cancel'}).json()['domainAction']['status']=='cancelled'
    assert home.client.post(path,json={'choice':'confirm'}).json()['domainAction']['status']=='cancelled'
    assert commerce.budget.repo.list_all_expenses()==[]


def test_unified_shopping_confirmation_replay_and_cancel(home,commerce):
    first=chat(home,'장보기에 두부 2모 추가해줘')
    answer=chat(home,'두부 1모 샀어',first['conversationId'])
    assert 'domainAction' in answer,answer
    assert answer['domainAction']['status']=='pending'
    item=commerce.shopping.list_items().items[0]
    assert item.purchased_qty==0
    legacy=commerce.client.post('/api/shopping/chat/confirm',json={'token':answer['domainAction']['token']})
    assert legacy.status_code==409
    path=f'/api/home/fridges/{home.fid}/conversations/{answer["conversationId"]}/domain-actions/{answer["domainAction"]["id"]}'
    for _ in range(2):
        response=home.client.post(path,json={'choice':'confirm'})
        assert response.status_code==200,response.text
    assert commerce.shopping.get_item(item.id).purchased_qty==1
    assert len(commerce.budget.repo.list_all_expenses())==1


def test_unified_multiple_shopping_targets_preserve_selection(home,commerce):
    from modules.shopping.schemas import ShoppingItemCreate
    first,_=commerce.shopping.add_item(ShoppingItemCreate(name='두부',planned_qty=2,unit='모'))
    second,_=commerce.shopping.add_item(ShoppingItemCreate(name='다른 두부',planned_qty=2,unit='모'))
    commerce.shopping.repo.save(second.model_copy(update={'name':'두부'}))
    answer=chat(home,'장보기에서 두부 1모 샀어')
    assert len(answer['domainChoices'])==2
    prefix=f'/api/home/fridges/{home.fid}/conversations/{answer["conversationId"]}/domain-actions/'
    selected=home.client.post(prefix+answer['domainChoiceId'],json={'choice':'target','itemId':second.id})
    assert selected.status_code==200,selected.text
    action=selected.json()['domainAction']
    assert home.client.post(prefix+action['id'],json={'choice':'confirm'}).status_code==200
    assert commerce.shopping.get_item(first.id).purchased_qty==0
    assert commerce.shopping.get_item(second.id).purchased_qty==1


def test_unified_missing_information_continues_with_saved_history(home,commerce,monkeypatch):
    from modules.shopping.parser import ParsedCommand
    seen=[]
    def interpret(text,history):
        seen.append(history)
        return ParsedCommand(intent='add',raw=text,item='두부',quantity=2 if text=='2모' else None,unit='모',engine='llm')
    monkeypatch.setattr('shared.llm.enabled',lambda:True)
    monkeypatch.setattr('modules.shopping.llm_parser.interpret',interpret)
    answer=chat(home,'장보기에 두부 추가해줘')
    assert answer['needs_clarification'] and commerce.shopping.list_items().items==[]
    answer=chat(home,'2모',answer['conversationId'])
    assert answer['domainAction']['status']=='pending'
    assert any(turn.text=='장보기에 두부 추가해줘' for turn in seen[-1])
    assert commerce.shopping.list_items().items==[]
    path=f'/api/home/fridges/{home.fid}/conversations/{answer["conversationId"]}/domain-actions/{answer["domainAction"]["id"]}'
    assert home.client.post(path,json={'choice':'cancel'}).status_code==200
    assert commerce.shopping.list_items().items==[]


def test_unified_expired_budget_confirmation_and_failed_write(home,commerce,monkeypatch):
    answer=chat(home,'오늘 점심으로 12000원 썼어')
    action=answer['domainAction'];cid=answer['conversationId']
    path=f'/api/home/fridges/{home.fid}/conversations/{cid}/domain-actions/{action["id"]}'
    original=commerce.budget.add_manual
    def unavailable(_):raise RuntimeError('controlled unavailable')
    monkeypatch.setattr(commerce.budget,'add_manual',unavailable)
    assert home.client.post(path,json={'choice':'confirm'}).status_code==500
    assert commerce.budget.repo.list_all_expenses()==[]
    monkeypatch.setattr(commerce.budget,'add_manual',original)
    assert home.client.post(path,json={'choice':'confirm'}).status_code==200
    assert len(commerce.budget.repo.list_all_expenses())==1
    another=chat(home,'오늘 저녁으로 8000원 썼어',cid)
    row=home.db.execute("SELECT id,content FROM messages WHERE role='assistant' ORDER BY id DESC LIMIT 1").fetchone()
    saved=json.loads(row['content']);saved['domainAction']['expiresAt']=0
    home.db.execute('UPDATE messages SET content=%s WHERE id=%s',(json.dumps(saved),row['id']))
    expired=path.rsplit('/',1)[0]+'/'+another['domainAction']['id']
    response=home.client.post(expired,json={'choice':'confirm'})
    assert response.json()['domainAction']['status']=='expired'
    assert len(commerce.budget.repo.list_all_expenses())==1


def test_unified_stream_replay_does_not_repeat_shopping_write(home,commerce,monkeypatch):
    from modules.home import router as routes
    from modules.home.transport import SSEBridge
    monkeypatch.setattr(routes,'SSEBridge',lambda request,uid,fid,body:SSEBridge(request,uid,fid,body,db_factory=lambda:nullcontext(home.db)))
    body={'requestId':str(uuid4()),'message':'장보기에 두부 2모 추가해줘'}
    path=f'/api/home/fridges/{home.fid}/chat/stream'
    for _ in range(2):
        response=home.client.post(path,json=body)
        assert response.status_code==200,response.text
        assert 'commerceChanged' in response.text
    assert len(commerce.shopping.list_items().items)==1
    assert home.db.count('messages')==2


def test_unified_browser_shares_conversation_and_confirms_from_another_page(home,commerce,monkeypatch):
    if os.getenv('AIMEAL_BROWSER_TESTS')!='1': pytest.skip('Opt-in browser checks')
    from modules.home import router as routes
    from modules.home.transport import SSEBridge
    from modules.home.templates import render_index
    monkeypatch.setattr(routes,'SSEBridge',lambda request,uid,fid,body:SSEBridge(request,uid,fid,body,db_factory=lambda:nullcontext(home.db)))
    root=Path(__file__).resolve().parents[1]
    initial={'profile':'시험 사용자','person':{'name':'시험 사용자'},'inventory':[],'catalog':[],'recommendations':[],
        'shortcutSlots':['fridge','recipes','shopping','budget'],'shopping':[],'timeline':[],'consumptions':[],'members':[],
        'budget':400000,'month':date.today().strftime('%Y-%m'),'userId':home.uid,'fridge':{'id':home.fid,'name':'시험 냉장고'},'role':'owner'}
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':1200,'height':900})
        errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
        def route(request):
            incoming=request.request;path=urlparse(incoming.url).path
            if path=='/aimeal/':
                request.fulfill(body=render_index((root/'web/index.html').read_text(encoding='utf-8'),root/'web'),content_type='text/html');return
            if path in ('/api/budget/page','/api/shopping/page'):
                module=path.split('/')[2]
                request.fulfill(path=str(root/f'modules/{module}/static/{module}.html'),content_type='text/html');return
            if path.startswith('/aimeal/') or '/page/' in path:
                if path.startswith('/aimeal/'): target=root/'web'/path[len('/aimeal/'):]
                else:
                    module=path.split('/')[2];target=root/f'modules/{module}/static'/path.split('/page/',1)[1]
                if target.is_file():request.fulfill(path=str(target));return
            if path=='/api/home/session': request.fulfill(json={'user':{'id':home.uid,'name':'시험 사용자'},'csrf':''});return
            if path=='/api/home/fridges':request.fulfill(json={'items':[{'id':home.fid,'name':'시험 냉장고','role':'owner'}]});return
            if path=='/api/home/invitations':request.fulfill(json={'items':[]});return
            if path=='/api/recipes/fridges':request.fulfill(json=[{'id':home.fid,'selected':True}]);return
            if path=='/api/home/active-fridge':request.fulfill(json={'fridge_id':home.fid});return
            if path==f'/api/home/fridges/{home.fid}/state':request.fulfill(json=initial);return
            if path.startswith(f'/api/activity/fridges/{home.fid}/activities'):
                response=home.client.get(path+'?'+urlparse(incoming.url).query)
                request.fulfill(status=response.status_code,body=response.content,content_type='application/json');return
            if path.startswith(('/api/home/','/api/budget/','/api/shopping/')):
                client=home.client if path.startswith('/api/home/') else commerce.client
                url=path+('?' + urlparse(incoming.url).query if urlparse(incoming.url).query else '')
                response=client.request(incoming.method,url,content=incoming.post_data,headers={'Content-Type':'application/json'})
                request.fulfill(status=response.status_code,body=response.content,content_type=response.headers.get('content-type','application/json'));return
            request.fulfill(status=404,json={})
        page.route('**/*',route)
        page.goto('http://localhost/aimeal/#chat')
        page.locator('#question').fill('장보기에 두부 2모 추가해줘')
        page.locator('#question').press('Enter')
        page.wait_for_function("document.querySelector('#conversation').textContent.includes('추가했어요')")
        page.goto('http://localhost/api/budget/page')
        page.get_by_role('button',name='채팅창 열기',exact=True).click()
        page.locator('#open-agent').click()
        frame=page.frame_locator('iframe[title="에이밀 공통 채팅"]')
        try:
            frame.locator('#conversation').get_by_text('장보기에 두부 2모 추가해줘',exact=True).wait_for(timeout=10000)
        except Exception:
            raise AssertionError({'errors':errors,'frames':[(f.url,f.locator('body').inner_text()[:1500]) for f in page.frames],
                'sheet':page.locator('#agent-sheet').inner_text()})
        page.locator('#agent-text').fill('그거 1모로 수정해줘');page.locator('#agent-text').press('Enter')
        frame.locator('#conversation').get_by_text('그거 1모로 수정해줘',exact=True).wait_for()
        inner=page.frames[-1]
        inner.wait_for_function('!chatPending && !conversationLoading')
        page.locator('#agent-text').fill('오늘 점심으로 12000원 썼어')
        # Wait for the preceding stream to finish before sending another turn.
        page.locator('#agent-text').press('Enter')
        frame.get_by_role('button',name='확인하고 반영',exact=True).click()
        frame.get_by_text('점심으로 12,000원을 기록했어요.',exact=False).wait_for()
        page.locator('#summary').get_by_text('12,000원',exact=True).wait_for()
        (root/'.cache').mkdir(exist_ok=True)
        page.locator('#agent-sheet').screenshot(path=str(root/'.cache/unified-budget-chat.png'))
        page.set_viewport_size({'width':390,'height':844})
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.locator('#agent-sheet').screenshot(path=str(root/'.cache/unified-budget-chat-mobile.png'))
        page.set_viewport_size({'width':1200,'height':900})
        page.goto('http://localhost/api/shopping/page')
        page.get_by_role('button',name='채팅창 열기',exact=True).click()
        page.locator('#composer-open').click()
        frame=page.frame_locator('iframe[title="에이밀 공통 채팅"]')
        frame.locator('#conversation').get_by_text('오늘 점심으로 12000원 썼어',exact=True).wait_for()
        page.goto('http://localhost/aimeal/#timeline')
        try:
            page.locator('#activity-content table').wait_for(timeout=7000)
        except Exception:
            raise AssertionError({'errors':errors,'body':page.locator('body').inner_text()[-2200:]})
        page.get_by_role('button',name='채팅창 열기',exact=True).click()
        page.locator('#activity-chat-open').click()
        frame=page.frame_locator('#activity-chat-log iframe')
        frame.locator('#conversation').get_by_text('오늘 점심으로 12000원 썼어',exact=True).wait_for()
        assert frame.locator('#activity-chat').count()==0  # No recursive host.
        page.locator('#activity-chat-input').fill('장보기에 양파 1개 추가해줘')
        page.locator('#activity-chat-input').press('Enter')
        frame.locator('#conversation').get_by_text('장보기에 양파 1개 추가해줘',exact=True).wait_for()
        frame.get_by_text('추가했어요',exact=False).last.wait_for()
        page.locator('#activity-chat-input').wait_for(state='visible')
        page.wait_for_function("!document.querySelector('#activity-chat-input').disabled")
        page.set_viewport_size({'width':390,'height':844})
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert page.locator('#activity-chat-sheet').evaluate('(el)=>el.scrollWidth<=el.clientWidth')
        page.locator('#activity-chat-sheet').screenshot(path=str(root/'.cache/unified-activity-chat-mobile.png'))
        page.get_by_role('button',name='닫기',exact=True).click()
        # Reopening keeps the conversation; Escape closes the native modal.
        page.locator('#activity-chat-open').click()
        frame.locator('#conversation').get_by_text('장보기에 양파 1개 추가해줘',exact=True).wait_for()
        page.keyboard.press('Escape')
        assert not page.locator('#activity-chat-sheet').is_visible()
        page.evaluate("navigate('chat')")
        assert not page.locator('#activity-chat').is_visible()
        page.locator('#conversation').get_by_text('장보기에 양파 1개 추가해줘',exact=True).wait_for()
        assert len(commerce.shopping.list_items().items)==2
        assert commerce.shopping.list_items().items[0].planned_qty==1
        assert len(commerce.budget.repo.list_all_expenses())==1
        assert not errors,errors
        browser.close()


def test_recipe_shopping_dedup_and_failed_validation_do_not_insert(commerce):
    client=commerce.client
    body={'name':'양파','planned_qty':1,'source':'recipe'}
    first=client.post('/api/shopping/items',json=body)
    assert first.status_code==201 and first.json()['created']
    second=client.post('/api/shopping/items',json=body)
    assert second.status_code==200 and second.json()['created'] is False
    assert first.json()['item']['id']==second.json()['item']['id']
    assert client.post('/api/shopping/items',json=dict(body,planned_qty=-1)).status_code==422
    assert client.get('/api/shopping/items').json()['total']==1


@pytest.mark.parametrize('fail',[False,True])
@pytest.mark.parametrize('batch',[False,True])
def test_direct_registration_activity_uses_same_transaction(monkeypatch,fail,batch):
    from modules.fridge.store import DbStore
    from modules.fridge.router import api_router
    from shared.login_scope import login_scope
    uid,fid=uuid4(),uuid4()
    rows=[];activities=[]
    class Connection:
        def execute(self,statement,params=()):
            if statement.startswith('insert into aimeal_home.inventory'):
                row=dict(id=uuid4(),name=params[1],display_name=params[2],amount=params[3],unit=params[4],expiry=params[5],notes=None,storage_method=params[6])
                rows.append(row)
                return SimpleNamespace(fetchone=lambda:row)
            if statement.startswith('INSERT INTO activities'):
                if fail and (not batch or activities):raise RuntimeError('Controlled activity failure')
                activities.append(params)
                return SimpleNamespace(rowcount=1)
            raise AssertionError(statement)
    @contextmanager
    def connection(self):
        before=deepcopy((rows,activities))
        try:yield Connection(),str(fid)
        except BaseException:
            rows[:],activities[:]=before
            raise
    monkeypatch.setattr(DbStore,'_conn',connection)
    monkeypatch.setattr('modules.fridge.store.current_user_id',lambda:uid)
    monkeypatch.setattr('modules.fridge.router.store',lambda:DbStore())
    app=FastAPI();app.include_router(api_router)
    app.dependency_overrides[login_scope]=lambda:None
    with TestClient(app,raise_server_exceptions=False) as client:
        payload={'name':'사과','amount':2,'unit':'개'}
        response=client.post('/api/fridge/items'+('/batch' if batch else ''),json=[payload,dict(payload,name='양파')] if batch else payload)
    assert response.status_code==(500 if fail else 201)
    assert len(rows)==len(activities)==(0 if fail else 2 if batch else 1)
    if not fail:
        assert activities[0][:3]==(str(fid),str(uid),'register')
        assert activities[0][5]=='직접 등록'


@pytest.fixture
def detail_ui(commerce):
    """Actual detail JS + browser events -> actual FastAPI shopping service."""
    if os.getenv('AIMEAL_BROWSER_TESTS')!='1':pytest.skip('Opt-in browser checks')
    playwright=pytest.importorskip('playwright.sync_api')
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page()
        env=SimpleNamespace(page=page,fid='test-fridge',selected='test-fridge',user='test-user',posts=[],fail_name=None,cook_calls=[],lost_cook=False,
            candidates=[{'name':'달걀','unit':'개','amount':3}],candidate_status=200,
            availability={'recipe_id':'test-recipe','fridge_id':'test-fridge','mapped_count':3,'owned_ingredients':['달걀'],'missing_ingredients':['양파']},availability_status=200)
        def route(request):
            incoming=request.request;path=urlparse(incoming.url).path
            if path=='/':request.fulfill(content_type='text/html',body='''<html lang="ko"><meta charset="utf-8"><button id="cook-done"><span>조리 완료</span></button><button id="add-shopping">장보기에 담기</button>
              <section id="ingredient-availability"></section><p id="action-status"></p><dialog id="action-dialog"><div class="dialog-head"><h2 id="action-title"></h2><button id="action-close">닫기</button></div>
              <p id="action-help"></p><div id="action-list"></div><p id="action-error" hidden></p><button id="action-confirm"></button></dialog></html>''')
            elif path=='/api/recipes/fridges':request.fulfill(json=[{'id':env.selected,'selected':True}])
            elif path=='/api/home/session':request.fulfill(json={'user':{'id':env.user}})
            elif path=='/api/recipes/test-recipe/ingredient-availability':request.fulfill(status=env.availability_status,
                json=env.availability if env.availability_status==200 else {'detail':'재료 조회 오류'})
            elif path=='/api/shopping/items':
                body=incoming.post_data_json
                env.posts.append(body)
                if env.fail_name==body['name']:
                    env.fail_name=None;request.fulfill(status=500,json={'detail':'통제된 저장 오류'});return
                response=commerce.client.post(path,json=body)
                request.fulfill(status=response.status_code,json=response.json())
            elif path=='/api/fridge/items/cook-candidates':request.fulfill(status=env.candidate_status,
                json=env.candidates if env.candidate_status==200 else {'detail':'후보 조회 서버 오류'})
            elif path=='/api/fridge/items/consume':
                env.cook_calls.append((incoming.url,incoming.post_data_json))
                if env.lost_cook:env.lost_cook=False;request.abort('failed')
                else:request.fulfill(json=[])
            else:request.abort()
        page.route('**/*',route)
        page.goto('http://localhost/')
        page.evaluate('''() => {
          window.current={recipe_id:'test-recipe',title:'달걀 요리',ingredients_raw:'달걀 1개, 양파 1개, 소금 약간'};
          window.fridgeId='test-fridge';window.$=id=>document.getElementById(id);
          window.element=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text)e.textContent=text;return e;};
        }''')
        source=(Path(__file__).resolve().parents[1]/'modules/recipes/static/detail.js').read_text(encoding='utf-8')
        page.add_script_tag(content=source[source.index('const compact='):])
        def reinstall():
            page.evaluate('''() => {
              window.current={recipe_id:'test-recipe',title:'달걀 요리',ingredients_raw:'달걀 1개'};
              window.fridgeId='test-fridge';window.$=id=>document.getElementById(id);
              window.element=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text)e.textContent=text;return e;};
            }''')
            page.add_script_tag(content=source[source.index('const compact='):])
        env.reinstall=reinstall
        yield env
        browser.close()


def test_ui_recipe_owned_missing_and_availability_errors(detail_ui):
    env=detail_ui;page=env.page
    page.evaluate('loadIngredientAvailability()')
    rows=page.locator('.ingredient-availability-row')
    assert rows.count()==2
    assert rows.nth(0).inner_text()=='보유하고 있는 식재료달걀'
    assert rows.nth(1).inner_text()=='부족한 식재료양파'
    assert env.posts==[] and env.cook_calls==[]
    page.evaluate("sessionStorage.setItem('aimeal-recipe-missing:test-fridge:test-recipe',JSON.stringify(['오래된 재료']))")
    page.get_by_role('button',name='장보기에 담기',exact=True).click()
    page.locator('#action-dialog').wait_for(state='visible')
    assert page.locator('#action-list .action-name').all_text_contents()==['양파']
    page.locator('#action-close').click()
    env.availability['missing_ingredients']=[]
    page.evaluate('loadIngredientAvailability()')
    assert '부족한 재료가 없어요!' in page.locator('#ingredient-availability').inner_text()
    env.availability_status=503
    page.evaluate('loadIngredientAvailability()')
    assert '확인하지 못했어요' in page.locator('#ingredient-availability').inner_text()
    assert page.locator('.ingredient-availability-row').count()==0


def test_ui_missing_list_to_actual_shopping_api_and_partial_retry(detail_ui,commerce):
    env=detail_ui;page=env.page
    page.evaluate("sessionStorage.setItem('aimeal-recipe-missing:test-fridge:test-recipe',JSON.stringify(['양파','두부']))")
    page.get_by_role('button',name='장보기에 담기',exact=True).click()
    page.locator('#action-dialog').wait_for(state='visible')
    assert page.locator('#action-list .action-name').all_text_contents()==['양파','두부']
    assert commerce.shopping.list_items().total==0  # Opening the dialog is not approval.
    env.fail_name='두부'
    page.locator('#action-confirm').click()
    page.locator('#action-error').wait_for(state='visible')
    assert commerce.shopping.list_items().total==1
    page.locator('#action-confirm').click()
    page.locator('#action-dialog').wait_for(state='hidden')
    assert [i.name for i in commerce.shopping.list_items().items]==['양파','두부']
    assert '이미 있던 1개 제외' in page.locator('#action-status').inner_text()
    assert '소금' not in [p['name'] for p in env.posts]


def test_ui_no_missing_and_other_fridge_cache_are_not_added(detail_ui):
    env=detail_ui;page=env.page
    page.evaluate("sessionStorage.setItem('aimeal-recipe-missing:test-fridge:test-recipe','[]')")
    page.get_by_role('button',name='장보기에 담기',exact=True).click()
    page.wait_for_function("document.querySelector('#action-status').textContent.includes('부족한 재료가 없어요')")
    assert env.posts==[]
    env.selected='different-fridge'
    page.get_by_role('button',name='장보기에 담기',exact=True).click()
    page.wait_for_function("document.querySelector('#action-status').textContent.includes('냉장고가 변경')")
    assert env.posts==[] and not page.locator('#action-dialog').is_visible()


def test_ui_unknown_cook_outcome_reopens_with_same_token_and_payload(detail_ui):
    env=detail_ui;page=env.page;env.lost_cook=True
    page.get_by_role('button',name='조리 완료',exact=True).click()
    page.locator('#action-confirm').click()
    page.locator('#action-error').wait_for(state='visible')
    page.locator('#action-close').click()
    page.reload();env.reinstall()
    page.get_by_role('button',name='조리 완료',exact=True).click()
    page.wait_for_function("document.querySelector('#action-title').textContent==='이전 조리 결과 확인'")
    assert len(env.cook_calls)==1  # No automatic write retry.
    page.locator('#action-confirm').click()
    page.locator('#action-dialog').wait_for(state='hidden')
    assert len(env.cook_calls)==2 and env.cook_calls[0]==env.cook_calls[1]
    assert page.locator('#cook-done').is_disabled()


def test_ui_account_changed_after_confirmation_dialog_does_not_write(detail_ui):
    env=detail_ui;page=env.page
    page.get_by_role('button',name='조리 완료',exact=True).click()
    page.locator('#action-dialog').wait_for(state='visible')
    env.user='another-user'
    page.locator('#action-confirm').click()
    page.locator('#action-error').wait_for(state='visible')
    assert '계정이 변경' in page.locator('#action-error').inner_text()
    assert env.cook_calls==[]


@pytest.mark.parametrize('status',[200,500])
def test_ui_empty_cooking_candidates_and_query_error_are_distinct(detail_ui,status):
    env=detail_ui;env.candidates=[];env.candidate_status=status;page=env.page
    page.get_by_role('button',name='조리 완료',exact=True).click()
    expected='일치하는 사용 가능한 냉장고 재료가 없어요' if status==200 else '후보 조회 서버 오류'
    page.wait_for_function('(text)=>document.querySelector("#action-status").textContent.includes(text)',arg=expected)
    assert not page.locator('#action-dialog').is_visible() and env.cook_calls==[]


def test_receipt_fridge_api_requires_confirmation_and_sends_once(commerce,monkeypatch):
    from modules.receipt.schemas import FridgeStatus
    calls=[]
    monkeypatch.setattr('modules.receipt.service.send_to_fridge',lambda items:(calls.append(items) or FridgeStatus.sent))
    client=commerce.client;rid=receipt_draft(commerce)
    line_id=commerce.receipt.get(rid).lines[0].id
    body={'line_ids':[line_id]}
    assert client.post(f'/api/receipt/receipts/{rid}/fridge',json=body).status_code==409
    assert calls==[] and commerce.budget.summary('2026-12').spent==0
    assert client.post(f'/api/receipt/receipts/{rid}/confirm',json={'request_id':'confirmed-fridge'}).status_code==200
    assert calls==[]  # Purchase approval alone did not approve stock.
    assert client.post(f'/api/receipt/receipts/{rid}/fridge',json=body).status_code==200
    assert client.post(f'/api/receipt/receipts/{rid}/fridge',json=body).status_code==200
    assert len(calls)==1 and calls[0][0].ingredient_name=='달걀'
    assert commerce.budget.summary('2026-12').spent==9000


def test_receipt_ui_observes_committed_purchase_after_lost_response(commerce):
    if os.getenv('AIMEAL_BROWSER_TESTS')!='1':pytest.skip('Opt-in browser checks')
    playwright=pytest.importorskip('playwright.sync_api')
    rid=receipt_draft(commerce);confirm_calls=[]
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page()
        def route(request):
            incoming=request.request;url=urlparse(incoming.url)
            if not url.path.startswith('/api/receipt/'):
                request.abort();return
            if url.path=='/api/receipt/page':
                target=Path(__file__).resolve().parents[1]/'modules/receipt/static/receipt.html'
                request.fulfill(path=str(target),content_type='text/html');return
            response=commerce.client.request(incoming.method,url.path+('?' + url.query if url.query else ''),
                **({'json':incoming.post_data_json} if incoming.post_data else {}))
            if url.path.endswith('/confirm'):
                confirm_calls.append(response.status_code)
                request.abort('failed');return  # Server committed; response was lost.
            request.fulfill(status=response.status_code,body=response.content,content_type=response.headers.get('content-type','application/json'))
        page.route('**/*',route)
        page.goto(f'http://localhost/api/receipt/page?id={rid}')
        page.get_by_role('button',name='구매 기록 확정',exact=True).click()
        page.wait_for_function("document.querySelector('#page-title-text').textContent.includes('확정됨')")
        assert confirm_calls==[200]
        assert commerce.budget.summary('2026-12').spent==9000
        assert len(commerce.budget.list_purchases(date(2026,12,1),date(2026,12,31)))==1
        assert page.get_by_role('button',name='구매 기록 확정',exact=True).count()==0
        browser.close()


def test_budget_calendar_and_purchase_history_ui_match_receipt(commerce):
    if os.getenv('AIMEAL_BROWSER_TESTS')!='1':pytest.skip('Opt-in browser checks')
    playwright=pytest.importorskip('playwright.sync_api')
    rid=receipt_draft(commerce)
    assert commerce.client.post(f'/api/receipt/receipts/{rid}/confirm',json={'request_id':'ui-budget-confirm'}).status_code==200
    root=Path(__file__).resolve().parents[1]
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page()
        page.add_init_script('''{
          const NativeDate=Date;window.Date=class extends NativeDate {
            constructor(...args){super(...(args.length?args:['2026-12-13T03:00:00Z']));}
            static now(){return new NativeDate('2026-12-13T03:00:00Z').getTime();}
          };
        }''')
        def route(request):
            incoming=request.request;url=urlparse(incoming.url)
            if url.path in ('/api/budget/page','/api/shopping/page'):
                module=url.path.split('/')[2]
                request.fulfill(path=str(root/f'modules/{module}/static/{module}.html'),content_type='text/html');return
            if not url.path.startswith(('/api/budget/','/api/shopping/')):request.abort();return
            response=commerce.client.request(incoming.method,url.path+('?' + url.query if url.query else ''))
            request.fulfill(status=response.status_code,body=response.content,content_type=response.headers.get('content-type','application/json'))
        page.route('**/*',route)
        page.goto('http://localhost/api/budget/page')
        page.wait_for_function("document.querySelector('#s-spent').textContent==='9,000원'")
        assert page.locator('#s-remaining').inner_text()=='391,000원'
        day=page.locator('#report').get_by_role('button',name='12월 12일 9,000원',exact=False)
        day.wait_for(state='visible')
        day.click()
        assert '2026-12-12' in page.locator('body').inner_text() or '12월 12일' in page.locator('body').inner_text()
        # A previously open page must refresh after back/forward cache restore.
        commerce.client.post('/api/budget/expenses',json={'item_name':'추가 테스트 지출','amount':1000,'spent_on':'2026-12-12'})
        page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
        page.wait_for_function("document.querySelector('#s-spent').textContent==='10,000원'")
        page.goto('http://localhost/api/shopping/page#history')
        page.wait_for_function("document.querySelector('#history-summary').textContent.includes('1건')")
        assert '달걀' in page.locator('#panel-history').inner_text()
        assert '12월 12일' in page.locator('#panel-history').inner_text()
        another=receipt_draft(commerce)
        assert commerce.client.post(f'/api/receipt/receipts/{another}/confirm',json={'request_id':'ui-history-2','allow_same_contents':True}).status_code==200
        page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
        page.wait_for_function("document.querySelector('#history-summary').textContent.includes('2건')")
        browser.close()
