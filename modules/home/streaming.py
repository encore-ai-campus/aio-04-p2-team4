"""Scoped live chat jobs, provider cancellation and durable partial answers."""
from shared import llm  # 냉장고 AI: Gemini→Groq (레시피만 OpenAI)
import hashlib
import json
import queue
import re
import socket
import threading
import time
from shared.home_activity.common import require, encode, now, transaction
from modules.home.conversations import create_conversation, owned_conversation
from modules.home.ai import conversation_history, fridge_context, stream_reply, AIUnavailable, GenerationCancelled
from modules.home.chat_inventory import plan_inventory_chat, commit_inventory_plan, hydrate_action, ensure_expiry_question_action
from modules.recipes.integration import is_recipe_question
from modules.agent.entrypoints import home_read_answer
from modules.agent.entrypoints import read_intents
from types import SimpleNamespace
from shared.home_activity.common import Problem

_jobs = {}
_registry_lock = threading.Lock()
REQUEST_ID = r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}'


def recover_abandoned_streams(db):
    """Startup only: a previous process cannot still own these pending replies."""
    for row in db.execute('SELECT id,content FROM messages WHERE role=%s AND content LIKE %s',('assistant','%"status":"generating"%')).fetchall():
        try: content = json.loads(row['content'])
        except ValueError: continue
        if isinstance(content,dict) and content.get('status') == 'generating':
            content.update(status='interrupted',notice='서버가 재시작되어 답변 생성이 중단됐어요. 다시 질문해 주세요.')
            db.execute('UPDATE messages SET content=%s WHERE id=%s',(encode(content),row['id']))
    db.execute('UPDATE chat_requests SET result=(SELECT content FROM messages WHERE id=chat_requests.assistant_message_id) WHERE result IS NULL')


def request_signature(body):
    data={key:body.get(key) for key in ('message','conversationId','newConversation')}
    if body.get('surface') in ('shopping','budget'): data['surface']=body['surface']
    return hashlib.sha256(encode(data).encode()).hexdigest()


class ChatJob:
    def __init__(self, handler, db_factory, request_id, query, cid, engine=None):
        self.uid, self.fid = handler.uid, handler.fid
        self.db_factory, self.request_id = db_factory, request_id
        self.inventory_values = handler.inventory_values
        self.lock = threading.RLock()
        self.cancelled = threading.Event()
        self.events = queue.Queue()
        self.upstream = None
        self.text, self.result = '', None
        self.finished_at = None
        self.started = time.monotonic()
        self.engine = engine or ('ai' if llm.enabled() else 'local')
        request=getattr(handler,'request',None)
        app=getattr(request,'app',None)
        self.recipe_provider=getattr(getattr(app,'state',None),'home_recipe_provider',None)
        self.read_agent=None
        self.load_legacy_context=False
        self.chat_surface=getattr(handler,'body',{}).get('surface','home')
        db = handler.db
        with transaction(db):
            require(not db.execute('SELECT 1 FROM chat_requests WHERE user_id=%s AND fridge_id=%s AND request_id=%s',(self.uid,self.fid,request_id)).fetchone(),'이미 처리한 요청이에요. 대화를 새로고침해 주세요.',409)
            if not cid: cid = create_conversation(db,self.uid,self.fid)
            conversation = owned_conversation(db,self.uid,self.fid,cid)
            title = conversation['title']
            if not db.execute('SELECT 1 FROM messages WHERE conversation_id=%s LIMIT 1',(cid,)).fetchone():
                title = ' '.join(query.split())[:40]
            self.meta = {'requestId':request_id,'conversationId':cid,'conversationTitle':title,'engine':self.engine}
            at = now()
            db.execute('INSERT INTO messages(user_id,fridge_id,conversation_id,role,content,created_at) VALUES(%s,%s,%s,%s,%s,%s)',(self.uid,self.fid,cid,'user',query,at))
            self.message_id = db.execute('INSERT INTO messages(user_id,fridge_id,conversation_id,role,content,created_at) VALUES(%s,%s,%s,%s,%s,%s)',
                (self.uid,self.fid,cid,'assistant',encode(dict(self.meta,text='',matches=[],status='generating')),at)).inserted_id
            db.execute('UPDATE conversations SET title=%s,updated_at=%s WHERE id=%s',(title,at,cid))
            db.execute('INSERT INTO chat_requests(user_id,fridge_id,request_id,signature,conversation_id,assistant_message_id) VALUES(%s,%s,%s,%s,%s,%s)',
                (self.uid,self.fid,request_id,request_signature(handler.body),cid,self.message_id))

    def attach_upstream(self, response):
        with self.lock:
            self.upstream = response
            if self.cancelled.is_set(): self._shutdown()

    def detach_upstream(self):
        with self.lock: self.upstream = None

    def _shutdown(self):
        # close() alone may wait on BufferedReader's read lock. shutdown wakes it.
        try:
            sock = self.upstream.fp.raw._sock
            sock.shutdown(socket.SHUT_RDWR)
        except (AttributeError,OSError,ValueError): pass

    def emit(self, delta):
        with self.lock:
            if self.cancelled.is_set() or self.result is not None: raise GenerationCancelled()
            self.text += delta
            self.events.put(('delta',{'text':delta}))

    def finish(self, answer=None, status='completed', visible=None, notice=None):
        with self.lock:
            if self.result is not None: return self.result
            if status != 'completed':
                self.cancelled.set(); self._shutdown()
            result = dict(answer or {'text':self.text if visible is None else self.text[:visible],'matches':[],'engine':self.engine})
            result.update(self.meta,status=status)
            # A local fallback has its own engine, despite an attempted AI call.
            if answer: result['engine'] = answer['engine']
            if notice: result['notice'] = notice
            with self.db_factory() as db:
                if hasattr(db, 'set_actor'): db.set_actor(self.uid)
                with transaction(db):
                    exists=db.execute('SELECT 1 FROM messages WHERE id=%s AND user_id=%s AND fridge_id=%s AND conversation_id=%s',(self.message_id,self.uid,self.fid,self.meta['conversationId'])).fetchone()
                    if exists and status=='completed':
                        result=commit_inventory_plan(db,self.uid,self.fid,self.meta['conversationId'],result,self.inventory_values)
                        from modules.agent.commerce import commit_commerce_plan
                        result=commit_commerce_plan(db,self.uid,self.fid,self.meta['conversationId'],result,self.request_id)
                        engine=result.get('engine',self.engine)
                        result.update(self.meta,status=status,engine=engine)
                    if not exists: result.update(saved=False,notice='대화가 삭제되어 답변을 저장하지 못했어요.')
                    updated = db.execute('UPDATE messages SET content=%s WHERE id=%s AND user_id=%s AND fridge_id=%s AND conversation_id=%s',
                        (encode(result),self.message_id,self.uid,self.fid,self.meta['conversationId'])).rowcount
                    if updated:
                        db.execute('UPDATE conversations SET updated_at=%s WHERE id=%s',(now(),self.meta['conversationId']))
                    db.execute('UPDATE chat_requests SET result=%s WHERE user_id=%s AND fridge_id=%s AND request_id=%s',(encode(result if updated else {'deleted':True}),self.uid,self.fid,self.request_id))
            if not updated:
                result.update(saved=False,notice='대화가 삭제되어 답변을 저장하지 못했어요.')
            self.result, self.finished_at = result, time.monotonic()
            self.events.put(('done',result) if updated else ('error',{'message':'대화가 삭제되어 답변을 저장하지 못했어요.'}))
            return result

    def stop(self, visible=None, interrupted=False):
        return self.finish(status='interrupted' if interrupted else 'stopped',visible=visible,
            notice='연결이 끊겨 답변 생성이 중단됐어요.' if interrupted else '답변 생성을 중지했어요.')


def _job_recipes(job,db,query='',include_metadata=False):
    if job.recipe_provider is None: return []
    return job.recipe_provider(db,job.fid,job.uid,query,include_metadata=include_metadata)


def _read_from_job(job,query):
    """Run only after SSE meta/stop registration, using this worker's DB."""
    from shared.home_activity.dependencies import require_member
    if job.cancelled.is_set(): raise GenerationCancelled()
    try:
        with job.db_factory() as db:
            handler=SimpleNamespace(uid=job.uid,fid=job.fid,db=db,
                chat_surface=job.chat_surface,
                agent_cancelled=job.cancelled.is_set,
                member=lambda fid:require_member(db,job.uid,fid),
                recommend_recipes=lambda query='',include_metadata=False:_job_recipes(job,db,query,include_metadata))
            from modules.agent.commerce import commerce_answer
            answer=commerce_answer(handler,query,job.meta['conversationId'])
            if answer is None: answer=home_read_answer(handler,query,job.meta['conversationId'])
    except Problem:
        if job.cancelled.is_set(): raise GenerationCancelled() from None
        raise
    if job.cancelled.is_set(): raise GenerationCancelled()
    return answer


def _run(job, query, history, context, fallback):
    planned=None
    try:
        if fallback.get('engine') in ('recipe-ingredients','single-agent'):
            job.emit(fallback['text'])
            job.finish(fallback)
            return
        reader=job.__dict__.get('read_agent')
        if reader is not None:
            answer=reader(job,query)
            if job.cancelled.is_set(): raise GenerationCancelled()
            if answer is not None:
                job.emit(answer['text']);job.finish(answer)
                return
        if job.cancelled.is_set(): raise GenerationCancelled()
        with job.db_factory() as db:
            planned=plan_inventory_chat(db,job.uid,job.fid,job.meta['conversationId'],query,job)
            if planned is None and job.__dict__.get('load_legacy_context'):
                if job.cancelled.is_set(): raise GenerationCancelled()
                recipes=_job_recipes(job,db,query)
                if job.cancelled.is_set(): raise GenerationCancelled()
                context=fridge_context(db,job.uid,job.fid,recipes) if llm.enabled() else None
                if job.cancelled.is_set(): raise GenerationCancelled()
                history=conversation_history(db,job.uid,job.fid,job.meta['conversationId']) if context is not None else []
        if job.cancelled.is_set(): raise GenerationCancelled()
        if planned is not None:
            job.finish(planned)
            return
        if context is None:
            job.emit(fallback['text']); job.finish(fallback)
        else:
            answer = stream_reply(query,history,context,job)
            with job.db_factory() as db:
                answer=ensure_expiry_question_action(db,job.uid,job.fid,job.meta['conversationId'],query,answer,job)
            job.finish(answer)
    except GenerationCancelled:
        if job.result is None: job.stop()
    except Problem as error:
        if job.result is None:
            job.finish(status='interrupted',notice=error.message)
    except AIUnavailable as error:
        if job.result is not None: return
        if job.text:
            job.finish(status='interrupted',notice=error.notice + ' 현재까지의 답변을 저장했어요.')
        else:
            result = dict(fallback,notice=error.notice + ' 기본 답변을 표시합니다.')
            try: job.emit(result['text']); job.finish(result)
            except GenerationCancelled: pass
    except Exception:
        # Never expose exception text or provider payloads.
        if job.result is None:
            try:
                if planned is not None:
                    dialogue=planned.get('_inventoryDialogue',{}).get('payload',{})
                    operation='처리' if planned.get('_inventoryEditPlan') or any(op['op']!='add' for op in dialogue.get('ops',[])) else '등록'
                    job.finish({'text':'냉장고 '+operation+' 결과를 확인하지 못했어요. 재고를 확인한 뒤 다시 시도해 주세요.','matches':[],'engine':'local','registrationError':True},status='interrupted')
                else: job.finish(status='interrupted',notice='답변 생성에 문제가 생겼어요. 잠시 후 다시 질문해 주세요.')
            except Exception:
                job.cancelled.set()
                job._shutdown()
                job.result = dict(job.meta,text=job.text,matches=[],status='interrupted',saved=False,
                    notice='답변을 저장하지 못했어요. 대화 목록을 새로고침해 주세요.')
                job.finished_at = time.monotonic()
                job.events.put(('error',{'message':'답변을 저장하지 못했어요. 대화 목록을 새로고침해 주세요.'}))


def start_chat_stream(handler, db_factory):
    request_id = handler.body.get('requestId')
    require(isinstance(request_id,str) and re.fullmatch(REQUEST_ID,request_id),'요청 ID를 확인해 주세요.')
    previous=handler.db.execute('SELECT * FROM chat_requests WHERE user_id=%s AND fridge_id=%s AND request_id=%s',(handler.uid,handler.fid,request_id)).fetchone()
    if previous:
        require(previous['signature']==request_signature(handler.body),'다른 질문에 사용한 요청 ID입니다.',409)
        require(previous['result'] is not None,'이미 처리 중인 질문이에요. 대화를 새로고침해 주세요.',409)
        owned_conversation(handler.db,handler.uid,handler.fid,previous['conversation_id'])
        result=json.loads(hydrate_action(handler.db,handler.uid,handler.fid,previous['conversation_id'],previous['result']))
        require(not result.get('deleted'),'삭제한 대화의 요청입니다. 새 질문으로 다시 시작해 주세요.',409)
        handler.close_connection=True
        handler.send_response(200); handler.send_header('Content-Type','text/event-stream; charset=utf-8'); handler.send_header('Cache-Control','no-store'); handler.send_header('Connection','close'); handler.end_headers()
        handler.wfile.write(('event: meta\ndata: '+encode({key:result[key] for key in ('requestId','conversationId','conversationTitle','engine')})+'\n\nevent: done\ndata: '+encode(result)+'\n\n').encode()); handler.wfile.flush()
        return
    query, cid, fallback = handler.prepare_chat()
    recipe_request = is_recipe_question(query)
    known_read=bool(read_intents(query))
    key = (handler.uid,handler.fid,request_id)
    with _registry_lock:
        for old_key, old in list(_jobs.items()):
            if old.finished_at is not None and time.monotonic()-old.finished_at > 120: _jobs.pop(old_key,None)
        require(key not in _jobs,'이미 처리한 생성 요청입니다.',409)
        require(not any(j.uid==handler.uid and j.fid==handler.fid and j.result is None for j in _jobs.values()),'이 냉장고에서 답변을 생성 중이에요. 중지한 뒤 다시 질문해 주세요.',409)
        require(sum(j.result is None for j in _jobs.values()) < 16,'답변 요청이 많아요. 잠시 후 다시 시도해 주세요.',429)
        job = ChatJob(handler,db_factory,request_id,query,cid,
            engine='recipe-ingredients' if recipe_request else 'single-agent' if known_read else None)
        job.read_agent=_read_from_job
        job.load_legacy_context=True
        _jobs[key] = job
    handler.close_connection = True
    def write(event, data):
        handler.wfile.write(('event: '+event+'\ndata: '+encode(data)+'\n\n').encode('utf-8'))
        handler.wfile.flush()
    try:
        handler.send_response(200)
        handler.send_header('Content-Type','text/event-stream; charset=utf-8')
        handler.send_header('Cache-Control','no-store')
        handler.send_header('X-Accel-Buffering','no')
        handler.send_header('X-Content-Type-Options','nosniff')
        handler.send_header('Connection','close')
        handler.end_headers()
        write('meta',job.meta)
        threading.Thread(target=_run,args=(job,query,[],None,fallback),daemon=True).start()
        while True:
            try: event, data = job.events.get(timeout=1)
            except queue.Empty:
                if time.monotonic()-job.started > 90: job.stop(interrupted=True)
                handler.wfile.write(b': keep-alive\n\n'); handler.wfile.flush()
                continue
            write(event,data)
            if event in ('done','error'): break
    except (OSError,ConnectionError):
        job.stop(interrupted=True)


def stop_chat_stream(handler, request_id):
    with _registry_lock: job = _jobs.get((handler.uid,handler.fid,request_id))
    require(job is not None,'생성 요청을 찾을 수 없습니다.',404)
    visible = handler.body.get('visibleCharacters')
    require(visible is None or type(visible) is int and 0 <= visible <= 6000,'표시한 답변 길이를 확인해 주세요.')
    interrupted = handler.body.get('interrupted',False)
    require(isinstance(interrupted,bool),'중단 상태를 확인해 주세요.')
    return handler.json(job.stop(visible=visible,interrupted=interrupted))
