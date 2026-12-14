"""Authentication/DB boundary for home and activity, without account CRUD.

The team may override get_current_user in app.dependency_overrides. The default
verifies a Supabase bearer token with GoTrue; user IDs from headers are not trusted.
"""
import json
import os
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID

import psycopg
from fastapi import Depends, Request
from shared.home_activity.common import Problem, require
from shared.home_activity.config import load_environment
from shared.home_activity.postgres import Database

load_environment()

@dataclass(frozen=True)
class CurrentUser:
    id: str

def identifier(value):
    try: return str(UUID(str(value)))
    except (ValueError,TypeError): raise Problem(400,'올바른 UUID를 입력해 주세요.') from None

def bearer(request):
    value = request.headers.get('authorization','')
    if not value: return None
    scheme, _, token = value.partition(' ')
    require(scheme.lower()=='bearer' and token.strip(),'로그인이 필요합니다.',401,'UNAUTHORIZED')
    return token.strip()

def verify_token(token):
    base = os.environ.get('SUPABASE_URL','').rstrip('/')
    key = os.environ.get('SUPABASE_PUBLISHABLE_KEY','')
    require(base.startswith('https://') and bool(key),'팀 인증 연결 설정이 필요합니다.',503,'AUTH_NOT_CONFIGURED')
    request = urllib.request.Request(base+'/auth/v1/user',headers={'Authorization':'Bearer '+token,'apikey':key})
    try:
        with urllib.request.urlopen(request,timeout=10) as response:
            user = json.load(response)
        return CurrentUser(identifier(user.get('id')))
    except urllib.error.HTTPError as error:
        if error.code in (401,403): raise Problem(401,'로그인이 만료되었어요. 다시 로그인해 주세요.','UNAUTHORIZED') from None
        raise Problem(503,'인증 서버에 연결할 수 없습니다.','AUTH_UNAVAILABLE') from None
    except (OSError,ValueError,Problem):
        raise Problem(503,'인증 응답을 확인할 수 없습니다.','AUTH_UNAVAILABLE') from None

def get_current_user(request: Request):
    token = bearer(request)
    require(token is not None,'로그인이 필요합니다.',401,'UNAUTHORIZED')
    return verify_token(token)

def get_optional_user(request: Request):
    token = bearer(request)
    return verify_token(token) if token else None

@contextmanager
def database():
    url = os.environ.get('DATABASE_URL','').strip()
    require(bool(url),'DATABASE_URL 설정이 필요합니다.',503,'DATABASE_NOT_CONFIGURED')
    db = None
    try:
        db = Database(url)
        yield db
    except (psycopg.errors.UndefinedTable,psycopg.errors.UndefinedColumn):
        raise Problem(503,'팀 공통 DB 스키마와 홈·활동기록 마이그레이션을 확인해 주세요.','SCHEMA_NOT_READY') from None
    except psycopg.OperationalError:
        raise Problem(503,'데이터베이스에 연결할 수 없습니다.','DATABASE_UNAVAILABLE') from None
    finally:
        if db is not None: db.close()

def get_db(user: CurrentUser = Depends(get_current_user)):
    with database() as db:
        db.set_actor(user.id)
        yield db

def require_member(db, uid, fid):
    row = db.execute('SELECT * FROM members WHERE fridge_id=%s AND user_id=%s',(identifier(fid),uid)).fetchone()
    require(row is not None,'이 냉장고에 접근할 수 없습니다.',403,'FORBIDDEN')
    return row
