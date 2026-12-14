"""프로젝트 .env만 읽는다. 접속 문자열/API 키를 출력하지 않는다."""
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT.parent / '.env', override=True)


def connect():
    url = os.getenv('DATABASE_URL')
    if not url:
        raise RuntimeError('프로젝트 .env에 DATABASE_URL이 필요합니다.')
    conn = psycopg.connect(url, connect_timeout=20, prepare_threshold=None)
    conn.execute('SET search_path TO public, extensions')
    return conn


def required_env(name):
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f'프로젝트 .env에 {name}이 필요합니다.')
    return value
