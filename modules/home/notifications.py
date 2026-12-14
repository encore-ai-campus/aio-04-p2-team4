"""Durable per-user notification receipts, scoped to eligible visible events."""
import hashlib
import re
from datetime import timedelta
from shared.home_activity.common import now, today, require, transaction

EXPIRY_NOTICE_DAYS = 3


def notification_key(kind, row):
    parts = [kind,str(row['id']),row['created_at']]
    if kind == 'ingredient':
        parts += [str(row['fridge_id']),row['expiry'] or '']
    return hashlib.sha256('|'.join(parts).encode()).hexdigest()


def read_keys(db, uid):
    return {row[0] for row in db.execute('SELECT notification_key FROM notification_reads WHERE user_id=%s',(uid,))}


def notification_fields(kind, row, seen):
    key = notification_key(kind,row)
    return {'notificationKey':key,'notificationRead':key in seen}


def received_invitations(db, uid):
    if not db.execute("SELECT to_regclass('invitations')").fetchone()[0]: return []
    seen = read_keys(db,uid)
    return [dict(row,**notification_fields('invitation',row,seen)) for row in db.execute(
        "SELECT i.id,i.fridge_id,i.created_at,f.name AS \"fridgeName\",u.name sender,i.status FROM invitations i JOIN fridges f ON f.id=i.fridge_id JOIN users u ON u.id=i.sender_id WHERE recipient_id=%s AND status='pending'",(uid,))]


def mark_notifications_read(db, uid, fid, body):
    keys = body.get('keys')
    require(isinstance(keys,list) and 1 <= len(keys) <= 500,'알림 키를 1~500개 입력해 주세요.')
    require(all(isinstance(key,str) and re.fullmatch(r'[a-f0-9]{64}',key) for key in keys),'알림 키를 확인해 주세요.')
    with transaction(db):
        eligible = {notification_key('invitation',row) for row in (db.execute(
            "SELECT * FROM invitations WHERE recipient_id=%s AND status='pending'",(uid,)) if db.execute("SELECT to_regclass('invitations')").fetchone()[0] else [])}
        start = today()
        eligible.update(notification_key('ingredient',row) for row in db.execute(
            'SELECT * FROM inventory WHERE fridge_id=%s AND amount>0 AND expiry>=%s AND expiry<=%s',
            (fid,start.isoformat(),(start+timedelta(days=EXPIRY_NOTICE_DAYS)).isoformat())))
        actual = sorted(set(keys) & eligible)
        at = now()
        db.executemany('INSERT INTO notification_reads(user_id,notification_key,read_at) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',
            [(uid,key,at) for key in actual])
    return {'readKeys':actual}
