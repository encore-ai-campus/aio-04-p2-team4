"""Adapt feature services to FastAPI, including disconnect-aware SSE."""
import queue
import threading
from pathlib import Path
import os

from fastapi.responses import JSONResponse, StreamingResponse

from modules.home.api import MainAPI
from modules.activity.api import ActivityAPI
from modules.home.photo_imports import PhotoImports
from modules.home.integrations import ingredient
from modules.home.streaming import start_chat_stream
from shared.home_activity.common import Problem, require
from shared.home_activity.dependencies import database, identifier, require_member
from shared.home_activity.config import PROJECT_ROOT
from modules.recipes.integration import is_recipe_question
from modules.agent.entrypoints import read_intents

class FeatureContext(MainAPI,ActivityAPI,PhotoImports):
    inventory_values = staticmethod(ingredient)

    def __init__(self, request, db, uid, body=None, fid=None):
        self.request, self.db, self.uid = request, db, uid
        self.body = body or {}
        self.fid = identifier(fid) if fid else None
        self.query = dict(request.query_params)
        self.headers = request.headers
        self.route = request.url.path
        if self.fid: self.member(self.fid)

    @property
    def data_dir(self):
        path = Path(os.environ.get('AIMEAL_DATA_DIR',str(PROJECT_ROOT/'var/home_activity'))).resolve()
        (path/'uploads').mkdir(parents=True,exist_ok=True)
        return path

    def member(self, fid, owner=False):
        row = require_member(self.db,self.uid,fid)
        require(not owner or row['role']=='owner','냉장고 소유자만 처리할 수 있습니다.',403)
        return row

    def recommend_recipes(self, query='', *, include_metadata=False):
        provider = getattr(self.request.app.state,'home_recipe_provider',None)
        if not provider:
            return []
        if include_metadata:
            return provider(self.db,self.fid,self.uid,query,include_metadata=True)
        return provider(self.db,self.fid,self.uid,query)

    def json(self, body, status=200, extra=None):
        return JSONResponse(body,status_code=status,headers=extra)

class EventWriter:
    def __init__(self, stream): self.stream=stream
    def write(self, value):
        while not self.stream.closed.is_set():
            try: self.stream.chunks.put(value,timeout=.2); return
            except queue.Full: continue
        raise ConnectionError('client disconnected')
    def flush(self): pass

class SSEBridge:
    def __init__(self, request, uid, fid, body, db_factory=database):
        self.request,self.uid,self.fid,self.body=request,uid,fid,body
        self.db_factory=db_factory
        self.chunks=queue.Queue(maxsize=256)
        self.closed=threading.Event()
        self.ready=threading.Event()
        self.error=None
        self.headers={}
        self.status=200

    def send_response(self,status): self.status=status
    def send_header(self,name,value): self.headers[name]=value
    def end_headers(self): self.ready.set()

    def run(self):
        try:
            with self.db_factory() as db:
                db.set_actor(self.uid)
                context=FeatureContext(self.request,db,self.uid,self.body,self.fid)
                context.agent_cancelled=self.closed.is_set
                context.wfile=EventWriter(self)
                context.send_response=self.send_response
                context.send_header=self.send_header
                context.end_headers=self.end_headers
                start_chat_stream(context,self.db_factory)
        except Problem as error:
            self.error=error
        except Exception:
            self.error=Problem(500,'답변 연결을 처리하지 못했어요.','INTERNAL_ERROR')
        finally:
            self.ready.set()
            # Unbounded put is avoided if a disconnected client stopped reading.
            while not self.closed.is_set():
                try: self.chunks.put(None,timeout=.2); break
                except queue.Full: continue

    def iterate(self):
        try:
            while True:
                value=self.chunks.get()
                if value is None: break
                yield value
        finally:
            self.closed.set()

    def response(self):
        threading.Thread(target=self.run,daemon=True).start()
        # 최초 레시피 검색에는 요청 해석·냉장고 임베딩 준비가 필요할 수 있습니다.
        query=str(self.body.get('message',''))
        if not self.ready.wait(90 if is_recipe_question(query) or read_intents(query) else 30):
            self.closed.set()
            raise Problem(504,'답변 연결 시간이 초과되었어요.','STREAM_TIMEOUT')
        if self.error: raise self.error
        # ASGI owns connection headers. Do not forward HTTP/1.1 Connection: close.
        return StreamingResponse(self.iterate(),status_code=self.status,media_type='text/event-stream',
            headers={'Cache-Control':'no-store','X-Accel-Buffering':'no','X-Content-Type-Options':'nosniff'})
