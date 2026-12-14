"""Shared automatic-activity entry point used by other team features."""
from shared.home_activity.common import now, encode
from psycopg.types.json import Jsonb

def activity(db, fid, uid, kind, label, detail='', source='직접 기록', timestamp=None, metadata=None):
    return db.execute('INSERT INTO activities(fridge_id,actor_id,type,label,detail,source,occurred_at,created_at,metadata) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                      (fid, uid, kind, label, detail, source, timestamp or now(), now(), Jsonb(metadata if metadata is not None else {}))).inserted_id


def public_activity(row):
    """Keep the existing API's JSON-string metadata contract after JSONB reads."""
    return dict(row, timestamp=row['occurred_at'], metadata=encode(row['metadata']))


def public_activities(rows, db, fridge_id):
    """Resolve old receipt labels in one fridge-scoped read, without rewriting logs."""
    from modules.receipt.display import store_name, shopping_activity_label
    rows=list(rows)
    ids={row['metadata'].get('receiptId') for row in rows
         if (row.get('metadata') or {}).get('event')=='receipt_fridge_registration'
         and type(row['metadata'].get('receiptId')) is int}
    stores={}
    if ids:
        stores={r['id']:store_name(r['store_raw'],r['store_label']) for r in db.execute(
            'SELECT id,store_raw,store_label FROM public.receipts WHERE fridge_id=%s AND id=ANY(%s::bigint[])',
            (fridge_id,list(ids))).fetchall()}
    result=[]
    for row in rows:
        item=public_activity(row)
        metadata=row.get('metadata') or {}
        if metadata.get('event')=='receipt_fridge_registration':
            item['label']=shopping_activity_label(stores.get(metadata.get('receiptId')) or metadata.get('storeName',''))
        result.append(item)
    return result


def recent_activities(db, fridge_id, limit=30):
    return public_activities(db.execute(
        "SELECT a.*,u.name actor FROM activities a JOIN users u ON a.actor_id=u.id "
        "WHERE fridge_id=%s ORDER BY occurred_at DESC,a.id DESC LIMIT %s",
        (fridge_id, limit)).fetchall(),db,fridge_id)
