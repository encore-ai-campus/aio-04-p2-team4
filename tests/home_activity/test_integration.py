"""Real PostgreSQL + FastAPI tests in a disposable database; no app data used.

Run: python -m unittest discover -s tests/home_activity -v
Set AIMEAL_TEST_DATABASE_URL to a PostgreSQL test admin with CREATEDB permission.
Only aimeal_test_* databases created by this suite can be dropped.
"""
import json
import os
import tempfile
import threading
import unittest
import uuid
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from fastapi.testclient import TestClient
from app import app
from shared.home_activity.common import today
from shared.home_activity.dependencies import CurrentUser,get_current_user,get_optional_user
from shared.home_activity.postgres import Database

ROOT=Path(__file__).resolve().parents[2]
TEAM_FIXTURE='''
CREATE TABLE profiles (id uuid PRIMARY KEY,name text NOT NULL,username text UNIQUE,profile text DEFAULT '{}',shortcuts text DEFAULT '[null,null,null,null,null]');
CREATE TABLE fridges (id uuid PRIMARY KEY,name text NOT NULL,owner_id uuid REFERENCES profiles(id));
CREATE TABLE members (fridge_id uuid REFERENCES fridges(id),user_id uuid REFERENCES profiles(id),role text,joined_at text,PRIMARY KEY(fridge_id,user_id));
CREATE TABLE fridge_ingredients (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),fridge_id uuid NOT NULL REFERENCES fridges(id),ingredient_name text NOT NULL,display_name text,quantity numeric(12,3) CHECK(quantity>=0),unit text,notes text,is_available boolean DEFAULT true,category text DEFAULT 'other',expiry text,created_by uuid NOT NULL REFERENCES profiles(id),updated_by uuid NOT NULL REFERENCES profiles(id),created_at timestamptz DEFAULT now(),updated_at timestamptz DEFAULT now());
'''

class SurfaceTests(unittest.TestCase):
    def test_public_pages_and_team_status_preserved(self):
        with TestClient(app) as client:
            self.assertEqual(client.get('/health').json(),{'status':'ok'})
            for name in ('fridge','recipes','shopping','budget','profile','auth'):
                response=client.get('/api/'+name+'/status')
                self.assertEqual(response.status_code,200,name)
                self.assertEqual(response.json()['status'],'ok',name)
            page=client.get('/aimeal/')
            self.assertEqual(page.status_code,200)
            self.assertNotIn('<!-- aimeal:main-',page.text)
            self.assertNotIn('src="./client.js',page.text)
            for path in ('styles.css','assets/aimeal_logo.svg','shared/home-activity-bridge.js','features/activity/calendar.js'):
                self.assertEqual(client.get('/aimeal/'+path).status_code,200,path)

    def test_unauthenticated_and_forged_user_header_rejected(self):
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/home/session').json()['user'],None)
            for path in ('/api/home/fridges','/api/activity/fridges/'+str(uuid.uuid4())+'/activities'):
                self.assertEqual(client.get(path,headers={'X-User-Id':str(uuid.uuid4())}).status_code,401)

    def test_supabase_validation_and_no_token_persistence(self):
        from shared.home_activity.dependencies import verify_token
        with patch.dict(os.environ,{'SUPABASE_URL':'','SUPABASE_PUBLISHABLE_KEY':''}):
            from shared.home_activity.common import Problem
            with self.assertRaises(Problem) as error: verify_token('invalid')
            self.assertEqual(error.exception.status,503)
        bridge=(ROOT/'web/shared/home-activity-bridge.js').read_text(encoding='utf-8')
        self.assertNotIn('localStorage.setItem',bridge)

@unittest.skipUnless(os.environ.get('AIMEAL_TEST_DATABASE_URL'),'AIMEAL_TEST_DATABASE_URL required')
class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin=os.environ['AIMEAL_TEST_DATABASE_URL']
        cls.name='aimeal_test_'+uuid.uuid4().hex
        with psycopg.connect(cls.admin,autocommit=True) as db:
            db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(cls.name)))
        cls.url=make_conninfo(cls.admin,dbname=cls.name)
        cls.temp=tempfile.TemporaryDirectory(prefix='aimeal-feature-')
        cls.env=patch.dict(os.environ,{'DATABASE_URL':cls.url,'OPENAI_API_KEY':'','LLM_PROVIDER':'','AIMEAL_DATA_DIR':cls.temp.name})
        cls.env.start()
        try:
            with psycopg.connect(cls.url,autocommit=True) as db:
                db.execute(TEAM_FIXTURE)
                db.execute((ROOT/'database/migrations/20261209_home_activity.sql').read_text(encoding='utf-8'))
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.clear()
        cls.env.stop(); cls.temp.cleanup()
        if not cls.name.startswith('aimeal_test_'): raise RuntimeError('Unsafe test database name')
        with psycopg.connect(cls.admin,autocommit=True) as db:
            db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(cls.name)))

    def setUp(self):
        self.uid,self.other,self.fid,self.foreign=map(lambda _:str(uuid.uuid4()),range(4))
        with self.db() as db:
            for uid in (self.uid,self.other): db.execute('INSERT INTO profiles(id,name,username) VALUES(%s,%s,%s)',(uid,'테스트',uid))
            for fid,uid in ((self.fid,self.uid),(self.foreign,self.other)):
                db.execute('INSERT INTO fridges(id,name,owner_id) VALUES(%s,%s,%s)',(fid,'테스트 냉장고',uid))
                db.execute('INSERT INTO members VALUES(%s,%s,%s,%s)',(fid,uid,'owner','2026-12-09'))
        app.dependency_overrides[get_current_user]=lambda:CurrentUser(self.uid)
        app.dependency_overrides[get_optional_user]=lambda:CurrentUser(self.uid)
        self.client=TestClient(app)
        self.home=f'/api/home/fridges/{self.fid}'
        self.activity=f'/api/activity/fridges/{self.fid}/activities'

    def tearDown(self):
        self.client.close(); app.dependency_overrides.clear()

    @contextmanager
    def db(self):
        db=Database(self.url)
        try: yield db
        finally: db.close()

    def post(self,path,body,expected=200,**kwargs):
        response=self.client.post(path,json=body,**kwargs)
        self.assertEqual(response.status_code,expected,response.text)
        return response.json()

    def chat(self,message,cid=None):
        return self.post(self.home+'/chat',{'message':message,**({'conversationId':cid} if cid else {'newConversation':True})})

    def choose(self,result,choice,**extra):
        return self.post(self.home+f'/conversations/{result["conversationId"]}/inventory-actions/{result["inventoryAction"]["id"]}',{'choice':choice,**extra})

    def add_stock(self,name='달걀',amount=5,unit='개',days=2):
        with self.db() as db:
            return db.execute('INSERT INTO fridge_ingredients(fridge_id,ingredient_name,display_name,quantity,unit,expiry,created_by,updated_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',(self.fid,name,name,amount,unit,(today()+timedelta(days=days)).isoformat(),self.uid,self.uid)).inserted_id

    def test_session_fridges_and_cross_fridge_access(self):
        self.assertEqual(self.client.get('/api/home/session').json()['user']['id'],self.uid)
        self.assertEqual([r['id'] for r in self.client.get('/api/home/fridges').json()['items']],[self.fid])
        for path in (f'/api/home/fridges/{self.foreign}/state',f'/api/activity/fridges/{self.foreign}/activities'):
            self.assertEqual(self.client.get(path).status_code,403)
        self.assertEqual(self.client.get('/api/home/fridges/not-a-uuid/state').status_code,400)

    def test_chat_history_and_conversation_delete(self):
        result=self.chat('안녕하세요')
        cid=result['conversationId']
        self.assertEqual(len(self.client.get(self.home+'/chat',params={'conversationId':cid}).json()['items']),2)
        self.chat('다음 질문',cid)
        self.assertEqual(len(self.client.get(self.home+'/conversations').json()['items']),1)
        self.assertEqual(self.client.request('DELETE',self.home+f'/conversations/{cid}',json={}).status_code,200)
        self.assertEqual(self.client.get(self.home+'/conversations').json()['items'],[])

    def test_missing_expiry_choices_and_idempotent_registration(self):
        result=self.chat('올리브유 한 병 냉장고에 추가해줘')
        self.assertEqual(result['inventoryAction']['status'],'pending',result)
        script=(ROOT/'web/features/main/chat-inventory.js').read_text(encoding='utf-8')
        for label in ['3일 후','7일 후','14일 후','21일 후(냉장보관이면 보통 21일)','미등록']:
            self.assertIn(label,script)
        self.choose(result,'days_21'); self.choose(result,'days_21')
        with self.db() as db:
            rows=db.execute('SELECT * FROM fridge_ingredients WHERE fridge_id=%s',(self.fid,)).fetchall()
            self.assertEqual(len(rows),1)
            self.assertEqual((rows[0]['ingredient_name'],rows[0]['display_name'],rows[0]['quantity'],rows[0]['unit']),('올리브유','올리브유',1,'병'))
            self.assertEqual(rows[0]['created_by'],self.uid)
            self.assertEqual(rows[0]['expiry'],(today()+timedelta(days=21)).isoformat())

    def test_explicit_expiry_registers_without_choices(self):
        result=self.chat('사과 2개 소비기한 5일 후로 냉장고에 저장해줘')
        self.assertTrue(result.get('inventoryChanged'),result)
        self.assertNotEqual(result.get('inventoryAction',{}).get('status'),'pending')

    def test_missing_quantity_followup(self):
        result=self.chat('냉장고에 사과 추가해줘')
        self.assertFalse(result.get('inventoryChanged'))
        next_result=self.chat('2개',result['conversationId'])
        self.assertEqual(next_result['inventoryAction']['status'],'pending',next_result)
        self.choose(next_result,'none')
        with self.db() as db:
            row=db.execute('SELECT quantity,expiry FROM fridge_ingredients WHERE fridge_id=%s',(self.fid,)).fetchone()
            self.assertEqual(row['quantity'],2); self.assertIsNone(row['expiry'])

    def test_partial_delete_confirms_and_logs_exact_discard(self):
        iid=self.add_stock()
        result=self.chat('달걀 2개 삭제해줘')
        self.assertEqual(result['inventoryAction']['status'],'confirm_delete',result)
        with self.db() as db: self.assertEqual(db.execute('SELECT quantity FROM fridge_ingredients WHERE id=%s',(iid,)).fetchone()[0],5)
        self.choose(result,'confirm'); self.choose(result,'confirm')
        with self.db() as db:
            self.assertEqual(db.execute('SELECT quantity FROM fridge_ingredients WHERE id=%s',(iid,)).fetchone()[0],3)
            records=db.execute("SELECT * FROM activities WHERE fridge_id=%s AND type='discard'",(self.fid,)).fetchall()
            self.assertEqual(len(records),1)
            self.assertEqual(records[0]['metadata']['amount'],2)

    def test_cancel_does_not_delete(self):
        iid=self.add_stock(); result=self.chat('달걀 2개 삭제해줘'); self.choose(result,'cancel')
        with self.db() as db: self.assertEqual(db.execute('SELECT quantity FROM fridge_ingredients WHERE id=%s',(iid,)).fetchone()[0],5)

    def test_inventory_quantity_update(self):
        iid=self.add_stock()
        result=self.chat('달걀 수량을 3개로 수정해줘')
        self.assertTrue(result.get('inventoryChanged'),result)
        with self.db() as db: self.assertEqual(db.execute('SELECT quantity,updated_by FROM fridge_ingredients WHERE id=%s',(iid,)).fetchone()['quantity'],3)

    def test_activity_registration_pagination_jsonb_and_delete(self):
        body={'type':'register','label':'재료 등록 테스트'}
        key=str(uuid.uuid4())
        created=self.post(self.activity,body,201,headers={'Idempotency-Key':key})
        self.assertEqual(created,self.post(self.activity,body,201,headers={'Idempotency-Key':key}))
        self.post(self.activity,{'type':'cook','label':'조리 테스트'},201)
        month=today().strftime('%Y-%m')
        first=self.client.get(self.activity,params={'month':month,'limit':1}).json()
        self.assertEqual(len(first['items']),1); self.assertTrue(first['nextCursor'])
        second=self.client.get(self.activity,params={'month':month,'cursor':first['nextCursor'],'limit':1}).json()
        self.assertEqual(second['items'][0]['id'],created['id'])
        item=second['items'][0]
        with self.db() as db:
            self.assertEqual(db.execute('SELECT pg_typeof(metadata)::text FROM activities WHERE id=%s',(created['id'],)).fetchone()[0],'jsonb')
        stale=self.client.request('DELETE',self.activity+'/'+str(item['id']),json={'createdAt':'stale'})
        self.assertEqual(stale.status_code,409)
        deleted=self.client.request('DELETE',self.activity+'/'+str(item['id']),json={'createdAt':item['created_at']})
        self.assertEqual(deleted.status_code,200)

    def test_invalid_activity_payload_and_membership(self):
        self.assertEqual(self.client.post(self.activity,json={'type':'discard','label':'폐기'}).status_code,400)
        self.assertEqual(self.client.get(self.activity,params={'month':'2026-99'}).status_code,400)
        self.assertEqual(self.client.post(self.home+'/chat',json=[]).status_code,422)

    def test_notification_read_and_new_expiry_notification(self):
        self.add_stock()
        snapshot=self.client.get(self.home+'/state').json()
        key=snapshot['inventory'][0]['notificationKey']
        self.assertFalse(snapshot['inventory'][0]['notificationRead'])
        self.post(self.home+'/notifications/read',{'keys':[key]})
        self.assertTrue(self.client.get(self.home+'/state').json()['inventory'][0]['notificationRead'])
        self.add_stock('사과')
        rows=self.client.get(self.home+'/state').json()['inventory']
        self.assertEqual(sum(not r['notificationRead'] for r in rows),1)

    def test_streaming_events_replay_and_stop_missing(self):
        body={'message':'안녕하세요','newConversation':True,'requestId':str(uuid.uuid4())}
        response=self.client.post(self.home+'/chat/stream',json=body)
        self.assertEqual(response.status_code,200,response.text)
        self.assertIn('text/event-stream',response.headers['content-type'])
        self.assertIn('event: meta',response.text); self.assertIn('event: delta',response.text); self.assertIn('event: done',response.text)
        replay=self.client.post(self.home+'/chat/stream',json=body)
        self.assertEqual(replay.status_code,200)
        self.assertIn('event: done',replay.text)
        bad=self.client.post(self.home+'/chat/stream',json={**body,'message':'다른 질문'})
        self.assertEqual(bad.status_code,409)
        self.assertEqual(self.client.post(self.home+'/chat/streams/'+str(uuid.uuid4())+'/stop',json={}).status_code,404)

    def test_stream_stop_persists_partial_answer(self):
        from starlette.requests import Request
        from modules.home.transport import SSEBridge
        from modules.home.ai import GenerationCancelled
        request=Request({'type':'http','method':'POST','path':self.home+'/chat/stream','headers':[],
            'query_string':b'','server':('testserver',80),'scheme':'http','app':app})
        started=threading.Event()
        def slow_reply(query,history,context,job):
            job.emit('조금씩 생성되는 답변'); started.set()
            if job.cancelled.wait(5): raise GenerationCancelled()
            return {'text':'완료','engine':'openai','matches':[]}
        rid=str(uuid.uuid4())
        bridge=SSEBridge(request,self.uid,self.fid,{'message':'추천해줘','newConversation':True,'requestId':rid})
        with patch.dict(os.environ,{'LLM_PROVIDER':'gemini','GEMINI_API_KEY':'mock-only'}),patch('modules.home.streaming.plan_inventory_chat',return_value=None),patch('modules.home.streaming.stream_reply',side_effect=slow_reply):
            bridge.response()
            self.assertTrue(started.wait(3))
            stopped=self.post(self.home+'/chat/streams/'+rid+'/stop',{'visibleCharacters':3})
            self.assertEqual(stopped['status'],'stopped'); self.assertEqual(stopped['text'],'조금씩')
            with self.db() as db:
                saved=json.loads(db.execute('SELECT result FROM chat_requests WHERE user_id=%s AND request_id=%s',(self.uid,rid)).fetchone()[0])
                self.assertEqual(saved['status'],'stopped'); self.assertEqual(saved['text'],'조금씩')
            bridge.closed.set()

    def test_photo_analysis_speech_contracts_and_upload_access(self):
        import base64
        import io
        from PIL import Image
        image=io.BytesIO(); Image.new('RGB',(4,4),'white').save(image,format='PNG')
        uploaded=self.post('/api/home/uploads',{'data':'data:image/png;base64,'+base64.b64encode(image.getvalue()).decode()},201)
        upload_id=uploaded['id']
        with patch('modules.home.photo_analysis.analyze_photo',return_value={'kind':'ingredients','items':[{'name':'양파','amount':1,'unit':'개'}]}):
            self.assertEqual(self.post('/api/home/uploads/'+upload_id+'/analyze',{})['kind'],'ingredients')
        with patch('modules.home.speech.transcribe_question',return_value={'text':'양파 추가해줘'}):
            self.assertEqual(self.post('/api/home/speech/transcribe',{'data':'test'})['text'],'양파 추가해줘')
        app.dependency_overrides[get_current_user]=lambda:CurrentUser(self.other)
        self.assertEqual(self.client.get('/api/home/uploads/'+upload_id).status_code,404)

    def test_receipt_registers_without_budget_or_rolls_back_missing_budget(self):
        body={'items':[{'name':'양파','amount':2,'unit':'개','total':3000}],'expense':0}
        self.post(self.home+'/receipts/import',body,headers={'Idempotency-Key':str(uuid.uuid4())})
        response=self.client.post(self.home+'/receipts/import',json={**body,'expense':3000},headers={'Idempotency-Key':str(uuid.uuid4())})
        self.assertEqual(response.status_code,503)
        with self.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM fridge_ingredients WHERE fridge_id=%s',(self.fid,)).fetchone()[0],1)

    def test_photo_final_registration_and_idempotency(self):
        body={'items':[{'name':'양파','amount':2,'unit':'개','expiry':''}],'expense':0}
        key=str(uuid.uuid4())
        self.post(self.home+'/ingredients/import',body,headers={'Idempotency-Key':key})
        self.post(self.home+'/ingredients/import',body,headers={'Idempotency-Key':key})
        with self.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM fridge_ingredients WHERE fridge_id=%s',(self.fid,)).fetchone()[0],1)

    def test_migration_repeat_preserves_activity(self):
        created=self.post(self.activity,{'type':'cook','label':'보존 테스트'},201)
        with self.db() as db:
            db.execute_script((ROOT/'database/migrations/20261209_home_activity.sql').read_text(encoding='utf-8'))
            self.assertEqual(db.execute('SELECT label FROM activities WHERE id=%s',(created['id'],)).fetchone()[0],'보존 테스트')

if __name__=='__main__': unittest.main()
