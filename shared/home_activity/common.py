"""Shared time, input validation, errors and transaction boundaries."""
import json
import math
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

UTC=timezone.utc
KST=timezone(timedelta(hours=9))

def now():
    return datetime.now(UTC).isoformat(timespec='microseconds')


def today():
    return datetime.now(KST).date()


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


class Problem(Exception):
    def __init__(self, status, message, code='INVALID_REQUEST'):
        self.status, self.message, self.code = status, message, code


def require(test, message, status=400, code='INVALID_REQUEST'):
    if not test:
        raise Problem(status, message, code)


def text_field(body, key, limit=120, required=True):
    value = body.get(key, '')
    require(isinstance(value, str), f'{key}: 문자열을 입력해 주세요.')
    value = value.strip()
    require(not required or bool(value), f'{key}: 값을 입력해 주세요.')
    require(len(value) <= limit, f'{key}: {limit}자 이내로 입력해 주세요.')
    return value


def number(body, key, minimum=0, maximum=100000000, default=None, integer=False):
    value = body.get(key, default)
    require(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value), f'{key}: 숫자를 입력해 주세요.')
    require(minimum <= value <= maximum, f'{key}: {minimum}~{maximum} 범위로 입력해 주세요.')
    require(not integer or int(value) == value, f'{key}: 정수로 입력해 주세요.')
    return int(value) if integer else round(value, 3)


@contextmanager
def transaction(db):
    db.execute('BEGIN')
    try:
        yield
        db.execute('COMMIT')
    except Exception:
        db.execute('ROLLBACK')
        raise


