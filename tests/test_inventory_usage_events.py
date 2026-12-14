"""삭제 재시도/사유 검증. DB 검증은 명시적 연결에서 변경을 전부 롤백합니다."""
from contextlib import contextmanager
from pathlib import Path
import os
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from modules.fridge.router import api_router
from modules.fridge.store import DbStore, MemoryStore
from modules.fridge.schemas import FridgeItemCreate
from shared.login_scope import login_scope


@pytest.fixture
def memory_api(monkeypatch):
    store = MemoryStore()
    item = store.create(FridgeItemCreate(name='토마토', amount=3, unit='개'))
    monkeypatch.setattr('modules.fridge.router.store', lambda: store)
    app = FastAPI(); app.include_router(api_router)
    app.dependency_overrides[login_scope] = lambda: None
    with TestClient(app) as client:
        yield store, item, client


@pytest.mark.parametrize('reason', ['use','discard','correction'])
def test_reason_is_required_and_retry_only_deducts_once(memory_api, reason):
    store,item,client = memory_api
    body = dict(amount=1,reason=reason,request_id=str(uuid4()))
    path = f'/api/fridge/items/{item.id}/remove'
    assert client.post(path,json=body).status_code == 200
    assert client.post(path,json=body).status_code == 200
    assert item.amount == 2
    assert client.post(path,json=dict(body,amount=2)).status_code == 409
    assert item.amount == 2


def test_missing_reason_invalid_reason_and_batch_are_checked(memory_api):
    store,item,client=memory_api
    path=f'/api/fridge/items/{item.id}/remove'
    for reason in [None,'unknown']:
        body=dict(amount=None,request_id=str(uuid4()))
        if reason:body['reason']=reason
        assert client.post(path,json=body).status_code==422
    body=dict(item_ids=[str(item.id)],reason='correction',request_id=str(uuid4()))
    assert client.post('/api/fridge/items/batch-delete',json=body).status_code==204
    assert client.post('/api/fridge/items/batch-delete',json=body).status_code==204
    assert store.all()==[]


@pytest.fixture
def db_usage(monkeypatch):
    url=os.getenv('AIMEAL_ROLLBACK_TEST_DATABASE_URL')
    if not url: pytest.skip('Opt-in DB check; all changes are rolled back')
    import psycopg
    from psycopg.rows import dict_row
    path=Path(__file__).resolve().parents[1]/'database/migrations/20261214_inventory_usage_events.sql'
    body=path.read_text().replace('BEGIN;','',1).rsplit('COMMIT;',1)[0]
    with psycopg.connect(url,row_factory=dict_row,connect_timeout=10) as conn:
        try:
            conn.execute(body,prepare=False)
            seed=conn.execute('''select m.fridge_id,m.user_id from public.fridge_members m
                join public.fridges f on f.id=m.fridge_id where m.use_yn and f.use_yn limit 1''').fetchone()
            if not seed:pytest.skip('Active membership required for rollback fixture')
            uid,fid=seed['user_id'],seed['fridge_id']
            conn.execute("select set_config('aimeal.actor_id',%s,true)",(str(uid),))
            @contextmanager
            def scoped(self):
                # Savepoints model the production transaction boundary without committing fixtures.
                with conn.transaction():yield conn,str(fid)
            monkeypatch.setattr(DbStore,'_conn',scoped)
            monkeypatch.setattr('modules.fridge.store.current_user_id',lambda:uid)
            monkeypatch.setattr('modules.fridge.removal.current_user_id',lambda:uid)
            yield conn,DbStore(),fid,uid
        finally:conn.rollback()


def stock(conn,fid,amount=3):
    return conn.execute('''insert into aimeal_home.inventory
        (fridge_id,name,display_name,amount,unit,storage_method)
        values(%s,'토마토','롤백 검증 토마토',%s,'개','냉장보관') returning id''',(fid,amount)).fetchone()['id']


@pytest.mark.parametrize('reason,expected_type,consumed',[
    ('use','use',True),('discard','discard',False),('correction','correction',False)])
def test_db_removal_activity_stats_retry_and_deleted_activity(db_usage,reason,expected_type,consumed):
    conn,store,fid,uid=db_usage
    iid=stock(conn,fid);request_id=uuid4();key='fridge-remove:'+str(request_id)
    store.remove_with_reason([iid],1,reason,request_id)
    store.remove_with_reason([iid],1,reason,request_id)
    assert conn.execute('select amount from aimeal_home.inventory where id=%s',(iid,)).fetchone()['amount']==2
    event=conn.execute('select * from public.ingredient_usage_events where event_key=%s',(key,)).fetchone()
    assert event['event_type']==expected_type and event['amount']==1
    assert (event['activity_id'] is None)==(reason=='correction')
    count=conn.execute('select count(*) n from aimeal_private.profile_consumption_events(%s) where event_key=%s',
                       (uid,'usage:'+key)).fetchone()['n']
    assert bool(count)==consumed
    if event['activity_id']:
        conn.execute('delete from public.activities where id=%s',(event['activity_id'],))
        assert conn.execute('select activity_id from public.ingredient_usage_events where event_key=%s',(key,)).fetchone()['activity_id'] is None
        store.remove_with_reason([iid],1,reason,request_id)
        assert conn.execute('select amount from aimeal_home.inventory where id=%s',(iid,)).fetchone()['amount']==2


def test_db_batch_missing_stock_and_excess_quantity_roll_back(db_usage):
    conn,store,fid,uid=db_usage;iid=stock(conn,fid)
    for ids,amount in [([iid,uuid4()],None),([iid],99)]:
        with pytest.raises(Exception):store.remove_with_reason(ids,amount,'use',uuid4())
        assert conn.execute('select amount from aimeal_home.inventory where id=%s',(iid,)).fetchone()['amount']==3
    other=stock(conn,fid,2)
    store.remove_with_reason([iid,other],None,'use',uuid4())
    assert conn.execute('select count(*) n from aimeal_home.inventory where id=any(%s)',([iid,other],)).fetchone()['n']==0


def test_db_statistics_insert_failure_rolls_back_stock_and_activity(db_usage):
    conn,store,fid,uid=db_usage;iid=stock(conn,fid);request_id=uuid4()
    conn.execute('''create or replace function pg_temp.fail_usage_insert() returns trigger
        language plpgsql as $$ begin raise exception 'controlled usage insert failure'; end $$''')
    conn.execute('''create trigger test_fail_usage before insert on public.ingredient_usage_events
        for each row execute function pg_temp.fail_usage_insert()''')
    with pytest.raises(Exception,match='controlled usage insert failure'):
        store.remove_with_reason([iid],1,'use',request_id)
    assert conn.execute('select amount from aimeal_home.inventory where id=%s',(iid,)).fetchone()['amount']==3
    assert conn.execute("select count(*) n from public.activities where metadata->>'requestId'=%s",(str(request_id),)).fetchone()['n']==0
    assert conn.execute('select count(*) n from public.operations where key=%s',('fridge-remove:'+str(request_id),)).fetchone()['n']==0


def test_db_recipe_activity_deleted_then_retry_keeps_stock_and_statistics(db_usage,monkeypatch):
    from modules.fridge.schemas import StockQuantity
    conn,store,fid,uid=db_usage
    recipe=conn.execute('''select r.id from public.recipes r
        join public.recipe_ingredient_mappings m on m.recipe_id=r.id
        join public.recipe_ingredient_dictionary d using(ingredient_id)
        where r.use_yn and d.name='토마토' limit 1''').fetchone()
    if not recipe:pytest.skip('A tomato recipe is required for this rollback fixture')
    iid=stock(conn,fid);request_id=uuid4()
    # Only fixture stock is eligible; do not involve any real inventory in this test.
    monkeypatch.setattr('modules.fridge.cooking.classify_stock',lambda conn,rid,rows:
                        {r['id']:'ok' if r['id']==iid else 'not_in_recipe' for r in rows})
    monkeypatch.setattr('modules.fridge.cooking.verify_requested_rows',lambda *args:None)
    requirement=StockQuantity(name='롤백 검증 토마토',amount=1,unit='개')
    store.consume_recipe([requirement],recipe['id'],request_id)
    key='cook:'+str(request_id)
    event=conn.execute('select * from public.ingredient_usage_events where event_key=%s',(key,)).fetchone()
    assert event['ingredient_name']=='토마토' and event['amount']==1
    conn.execute('delete from public.activities where id=%s',(event['activity_id'],))
    store.consume_recipe([requirement],recipe['id'],request_id)
    assert conn.execute('select amount from aimeal_home.inventory where id=%s',(iid,)).fetchone()['amount']==2
    assert conn.execute('select count(*) n from public.ingredient_usage_events where event_key=%s',(key,)).fetchone()['n']==1


def test_edit_unit_changes_current_stock_without_consumption(memory_api):
    store,item,client=memory_api
    response=client.patch(f'/api/fridge/items/{item.id}',json={'amount':1000,'unit':'g','expires_on':None})
    assert response.status_code==200
    assert response.json()['unit']=='g' and item.amount==1000
    assert client.patch(f'/api/fridge/items/{item.id}',json={'amount':1,'unit':'  ','expires_on':None}).status_code==422


def test_db_unit_correction_is_not_consumption_and_old_usage_units_survive(db_usage):
    from modules.fridge.schemas import FridgeItemUpdate
    conn,store,fid,uid=db_usage;iid=stock(conn,fid)
    conn.execute('''insert into public.fridge_ingredients_notes(ingredient_id,fridge_id,created_by,notes)
        values(%s,%s,%s,'단위 수정 전 메모')''',(iid,fid,uid))
    request_id=uuid4()
    store.remove_with_reason([iid],1,'use',request_id)
    updated=store.update(iid,FridgeItemUpdate(amount=500,unit='g',expires_on=None))
    assert updated.unit=='g' and updated.amount==500
    assert [memo.text for memo in updated.memos]==['단위 수정 전 메모']
    assert updated.id!=iid
    assert conn.execute('select id from aimeal_home.inventory where id=%s',(iid,)).fetchone() is None
    current=conn.execute('select amount,unit from aimeal_home.inventory where id=%s',(updated.id,)).fetchone()
    assert current['unit']=='g' and current['amount']==500
    old=conn.execute('select amount,unit from public.ingredient_usage_events where event_key=%s',('fridge-remove:'+str(request_id),)).fetchone()
    assert old['amount']==1 and old['unit']=='개'


def test_db_statistics_all_materials_counts_units_and_corrections(db_usage):
    from psycopg.types.json import Jsonb
    conn,store,fid,uid=db_usage
    path=Path(__file__).resolve().parents[1]/'database/migrations/20261214_consumption_statistics.sql'
    body=path.read_text().replace('BEGIN;','',1).rsplit('COMMIT;',1)[0]
    conn.execute(body,prepare=False)
    # Unique ingredient names let us assert deltas without altering existing records.
    before=conn.execute('select aimeal_private.consumption_statistics(%s) s',(uid,)).fetchone()['s']
    prefix='stats-'+str(uuid4())
    def add(kind,key,ingredients):
        conn.execute('select aimeal_private.record_inventory_usage(%s,%s,%s,%s,statement_timestamp(),%s,NULL,%s)',
                     (fid,uid,key,kind,Jsonb(ingredients),Jsonb({})))
    ingredients=[{'name':prefix+str(i),'amount':i+1,'unit':'g'} for i in range(6)]
    add('cook',prefix+'cook',ingredients)
    # Same ingredient, same event, two units is one use; quantities stay separate.
    add('use',prefix+'use',[{'name':prefix+'0','amount':1,'unit':'개'},{'name':prefix+'0','amount':200,'unit':'g'}])
    add('discard',prefix+'discard',[{'name':prefix+'1','amount':3,'unit':'g'}])
    add('correction',prefix+'correction',[{'name':prefix+'2','amount':9,'unit':'g'}])
    result=conn.execute('select aimeal_private.consumption_statistics(%s) s',(uid,)).fetchone()['s']
    assert result['usage_record_count']==before['usage_record_count']+7
    assert result['ingredient_kind_count']==before['ingredient_kind_count']+6
    assert result['removal_record_count']==before['removal_record_count']+2
    assert len(result['top_ingredients'])==5
    totals={r['name']:r for r in result['ingredient_totals']}
    units={r['unit']:r['total'] for r in totals[prefix+'0']['amounts']}
    assert units=={'g':201,'개':1}
    conn.execute("select set_config('request.jwt.claim.sub',%s,true)",(str(uid),))
    profile=conn.execute('select public.aimeal_profile() p').fetchone()['p']
    assert profile['consumption_statistics']['usage_record_count']==result['usage_record_count']
    conn.execute(body,prepare=False)
    assert conn.execute('select aimeal_private.consumption_statistics(%s) s',(uid,)).fetchone()['s']['usage_record_count']==result['usage_record_count']
