"""Receipt inventory/activity commit together, including retries and failures."""
from contextlib import contextmanager
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from modules.receipt import fridge_activity as registration
from modules.receipt.schemas import FridgeHandoffItem, FridgeStatus, Storage
from modules.receipt.service import ReceiptService, send_to_fridge, ReceiptError
from modules.fridge.schemas import FridgeItemCreate
from shared.database import scoped


class HandoffConnection:
    def __init__(self):
        self.member=True; self.receipt=True; self.status='confirmed'
        self.lines={i:{'id':i,'kind':'product','fridge_status':'not_selected'} for i in range(1,8)}
        self.inventory=[]; self.activities=[]; self.lock=RLock()
        self.fail_activity=False; self.fail_item=None
        self.store_raw='테스트마트 강남점'

    def execute(self,query,params=()):
        q=' '.join(query.lower().split()); one=None; rows=[]
        if q.startswith('select 1 from public.fridges'):
            one={'member':True} if self.member else None
        elif q.startswith('select id,status from public.receipts'):
            assert 'for no key update' in q
            one={'id':params[0],'status':self.status} if self.receipt else None
        elif q.startswith('select set_config'):
            pass
        elif q.startswith('select id,kind,fridge_status'):
            rows=[deepcopy(self.lines[i]) for i in params[2] if i in self.lines]
        elif q.startswith('select metadata'):
            rows=[{'metadata':deepcopy(a['metadata'])} for a in self.activities if str(a['metadata']['receiptId'])==params[2]]
        elif q.startswith('select store_raw,store_label'):
            one={'store_raw':self.store_raw,'store_label':None} if self.receipt else None
        elif q.startswith('insert into aimeal_home.inventory'):
            if self.fail_item==params[1]: raise RuntimeError('stock failure')
            one={'id':uuid4()}; self.inventory.append({'id':one['id'],'name':params[1],'amount':params[3]})
        elif q.startswith('insert into public.activities'):
            if self.fail_activity: raise RuntimeError('activity failure')
            one={'id':len(self.activities)+1}
            self.activities.append({'label':params[2],'source':params[4],'metadata':deepcopy(params[7].obj)})
        elif q.startswith('update public.receipt_lines'):
            for i in params[2]: self.lines[i]['fridge_status']='sent_to_fridge'
        else:
            raise AssertionError(query)
        return Mock(fetchone=lambda:one,fetchall=lambda:rows)


@pytest.fixture
def handoff(monkeypatch):
    conn=HandoffConnection(); uid,fid=uuid4(),uuid4()
    @contextmanager
    def pooled():
        with conn.lock:
            before=deepcopy((conn.lines,conn.inventory,conn.activities))
            try: yield conn
            except BaseException:
                conn.lines,conn.inventory,conn.activities=before
                raise
    monkeypatch.setattr(registration,'pooled',pooled)
    return conn,uid,fid


def batch(ids=range(1,7)):
    names=['우유','어묵','콩나물','배추','사과','달걀','양파']
    items=[FridgeHandoffItem(receipt_id=69,receipt_line_id=i,raw_name=names[i-1],display_name=names[i-1],
        ingredient_name=names[i-1],quantity=1,unit='개',category='기타',storage=Storage.fridge,
        purchased_on=date(2026,12,12),store_label='',status=FridgeStatus.not_selected) for i in ids]
    payloads=[FridgeItemCreate(name=i.display_name,ingredient_name=i.ingredient_name,amount=i.quantity,
        unit=i.unit,storage_method='refrigerated') for i in items]
    return items,payloads


def submit(handoff,ids=range(1,7)):
    conn,uid,fid=handoff
    with scoped(uid,fid): registration.register_receipt_inventory(*batch(ids))


def test_six_registered_with_one_activity_and_retries_do_not_duplicate(handoff):
    conn,_,_=handoff
    submit(handoff); submit(handoff)
    assert len(conn.inventory)==6
    assert len(conn.activities)==1
    event=conn.activities[0]
    assert event['label']=='테스트마트 강남점에서 장을 봤어요'
    assert event['source']=='영수증 등록'
    assert event['metadata']['receiptId']==69
    assert event['metadata']['receiptLineIds']==list(range(1,7))
    assert len(event['metadata']['inventoryLotIds'])==6


def test_concurrent_retry_and_different_order_do_not_duplicate(handoff):
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures=[workers.submit(submit,handoff,ids) for ids in [range(1,7),range(6,0,-1)]]
        for future in futures: future.result(timeout=5)
    assert len(handoff[0].inventory)==6
    assert len(handoff[0].activities)==1


def test_missing_store_uses_neutral_shopping_label(handoff):
    handoff[0].store_raw=None
    submit(handoff)
    assert handoff[0].activities[0]['label']=='영수증으로 장을 봤어요'


def test_old_activity_display_resolves_store_without_updating_saved_record():
    from modules.activity.repository import public_activities
    row={'id':1,'label':'영수증 식재료 6종을 등록했어요.','occurred_at':'2026-12-13T00:00:00+00:00',
         'metadata':{'event':'receipt_fridge_registration','receiptId':69}}
    db=Mock()
    db.execute.return_value.fetchall.return_value=[{'id':69,'store_raw':'테스트마트','store_label':None}]
    result=public_activities([row,deepcopy(row)],db,'selected-fridge')
    assert [r['label'] for r in result]==['테스트마트에서 장을 봤어요']*2
    assert row['label']=='영수증 식재료 6종을 등록했어요.'
    db.execute.assert_called_once()
    assert db.execute.call_args.args[1]==('selected-fridge',[69])


def test_activity_failure_rolls_back_stock_and_sent_status(handoff):
    conn,_,_=handoff; conn.fail_activity=True
    with pytest.raises(RuntimeError,match='activity failure'): submit(handoff)
    assert conn.inventory==[] and conn.activities==[]
    assert all(l['fridge_status']=='not_selected' for l in conn.lines.values())
    conn.fail_activity=False; submit(handoff)
    assert len(conn.inventory)==6 and len(conn.activities)==1


def test_mid_batch_stock_failure_is_atomic(handoff):
    conn,_,_=handoff; conn.fail_item='콩나물'
    with pytest.raises(RuntimeError,match='stock failure'): submit(handoff)
    assert conn.inventory==[] and conn.activities==[]
    assert conn.lines[1]['fridge_status']=='not_selected'


def test_additional_selection_records_only_new_lines(handoff):
    submit(handoff,[1,2]); submit(handoff,[1,2,3,4,5,6])
    conn,_,_=handoff
    assert len(conn.inventory)==6
    assert [a['metadata']['receiptLineIds'] for a in conn.activities]==[[1,2],[3,4,5,6]]


def test_durable_activity_marker_protects_against_stale_outer_save(handoff):
    submit(handoff)
    conn,_,_=handoff
    for line in conn.lines.values(): line['fridge_status']='not_selected'
    submit(handoff)
    assert len(conn.inventory)==6 and len(conn.activities)==1
    assert conn.lines[1]['fridge_status']=='sent_to_fridge'


def test_sent_status_still_prevents_duplicates_after_activity_is_deleted(handoff):
    submit(handoff); handoff[0].activities=[]; submit(handoff)
    assert len(handoff[0].inventory)==6
    assert handoff[0].activities==[]


@pytest.mark.parametrize('problem,status',[('member',403),('receipt',404),('status',409),('line',422)])
def test_access_and_receipt_line_validation_before_any_write(handoff,problem,status):
    conn,_,_=handoff
    if problem=='status': conn.status='cancelled'
    elif problem=='line': conn.lines.pop(6)
    else: setattr(conn,problem,False)
    with pytest.raises(HTTPException) as error: submit(handoff)
    assert error.value.status_code==status
    assert conn.inventory==[] and conn.activities==[]


def test_prevalidate_all_payloads_before_handoff(monkeypatch):
    items,_=batch([1,2]);items[1]=items[1].model_copy(update={'ingredient_name':None})
    register=Mock();monkeypatch.setattr(registration,'register_receipt_inventory',register)
    with pytest.raises(ReceiptError): send_to_fridge(items)
    register.assert_not_called()


def test_confirm_commits_purchases_before_fridge_stage(monkeypatch):
    service=ReceiptService(Mock()); stages=[]
    item=SimpleNamespace(id=7,to_fridge=True,fridge_status=FridgeStatus.not_selected)
    result=SimpleNamespace(receipt=SimpleNamespace(lines=[item]),created=True,message='구매 확정.')
    service._confirm_purchases=Mock(side_effect=lambda *args:(stages.append('purchase_done') or result))
    service.send_fridge=Mock(side_effect=lambda *args:(stages.append('registration') or result.receipt))
    service._confirm_result=Mock(return_value='done')
    assert service.confirm(69,'retry-key')=='done'
    assert stages==['purchase_done','registration']
