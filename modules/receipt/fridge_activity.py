"""Atomic receipt stock handoff and activity log, using existing tables only.

Like fridge.DbStore, use the existing server pool for the home inventory view.
Verify current membership and receipt ownership explicitly before every write.
The receipt row lock serializes workers; persisted line status and activity line
IDs make retries safe without adding a unique index or another table.
"""
from decimal import Decimal

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from shared.database import current_fridge, current_user_id, pooled
from shared.home_activity.common import now
from modules.fridge.store import _STORAGE_DB_VALUES
from .display import store_name, shopping_activity_label

EVENT = 'receipt_fridge_registration'
SOURCE = '영수증 등록'
SENT_VALUES = ('sent_to_fridge', 'pending_fridge_module')


def lock_receipt(conn, fridge_id, user_id, receipt_id):
    # Existing server access pattern, without new grants or SECURITY DEFINER.
    member = conn.execute('''SELECT 1 FROM public.fridges f
        JOIN public.fridge_members m ON m.fridge_id=f.id
        WHERE f.id=%s AND f.use_yn AND m.user_id=%s AND m.use_yn''',
        (fridge_id,user_id)).fetchone()
    if member is None:
        raise HTTPException(403,'이 냉장고에 접근할 수 없습니다.')
    receipt = conn.execute('''SELECT id,status FROM public.receipts
        WHERE id=%s AND fridge_id=%s FOR NO KEY UPDATE''',(receipt_id,fridge_id)).fetchone()
    if receipt is None:
        raise HTTPException(404,'영수증을 찾을 수 없습니다.')
    if receipt['status'] != 'confirmed':
        raise HTTPException(409,'구매 기록을 확정한 뒤에 냉장고에 넣을 수 있어요.')


def recorded_line_ids(conn, fridge_id, receipt_id):
    rows = conn.execute('''SELECT metadata FROM public.activities
        WHERE fridge_id=%s AND type='register' AND metadata->>'event'=%s
          AND metadata->>'receiptId'=%s''',(fridge_id,EVENT,str(receipt_id))).fetchall()
    return {int(line_id) for row in rows for line_id in row['metadata'].get('receiptLineIds',[])}


def record_registration(conn, fridge_id, user_id, receipt_id, items, lot_ids, *, occurred_at=None, backfilled=False):
    """Call while holding the receipt lock; supports explicitly approved repair."""
    if not items:
        return None
    timestamp=now()
    receipt=conn.execute('''SELECT store_raw,store_label FROM public.receipts
        WHERE id=%s AND fridge_id=%s''',(receipt_id,fridge_id)).fetchone()
    store=store_name(receipt['store_raw'],receipt['store_label']) if receipt else ''
    metadata={'event':EVENT,'receiptId':receipt_id,
        'receiptLineIds':[item['receipt_line_id'] for item in items],
        'inventoryLotIds':[str(lot_id) for lot_id in lot_ids],
        'items':items,'backfilled':backfilled,'storeName':store}
    detail=', '.join(f"{item['ingredient_name']} {item['quantity']:g}{item['unit']}" for item in items)
    row=conn.execute('''INSERT INTO public.activities
        (fridge_id,actor_id,type,label,detail,source,occurred_at,created_at,metadata)
        VALUES(%s,%s,'register',%s,%s,%s,%s,%s,%s) RETURNING id''',
        (fridge_id,user_id,shopping_activity_label(store),detail,SOURCE,
         occurred_at or timestamp,timestamp,Jsonb(metadata))).fetchone()
    return row['id']


def register_receipt_inventory(items, payloads):
    if not items:
        return
    fridge_id,user_id=current_fridge(),current_user_id()
    if fridge_id is None or user_id is None:
        raise HTTPException(401,'로그인이 필요해요.')
    fridge_id,user_id=str(fridge_id),str(user_id)
    receipt_ids={item.receipt_id for item in items}
    if len(receipt_ids)!=1 or len({item.receipt_line_id for item in items})!=len(items):
        raise HTTPException(422,'같은 영수증의 중복 없는 품목을 선택해 주세요.')
    receipt_id=items[0].receipt_id
    with pooled() as conn:
        lock_receipt(conn,fridge_id,user_id,receipt_id)
        conn.execute("SELECT set_config('aimeal.actor_id',%s,true)",(user_id,))
        lines=conn.execute('''SELECT id,kind,fridge_status FROM public.receipt_lines
            WHERE receipt_id=%s AND fridge_id=%s AND id=ANY(%s::bigint[]) FOR NO KEY UPDATE''',
            (receipt_id,fridge_id,[item.receipt_line_id for item in items])).fetchall()
        by_id={line['id']:line for line in lines}
        if len(by_id)!=len(items) or any(line['kind']!='product' for line in lines):
            raise HTTPException(422,'이 영수증의 상품을 다시 확인해 주세요.')
        recorded=recorded_line_ids(conn,fridge_id,receipt_id)
        registered=[]; lot_ids=[]
        for item,payload in zip(items,payloads,strict=True):
            line=by_id[item.receipt_line_id]
            if line['fridge_status'] in SENT_VALUES or item.receipt_line_id in recorded:
                continue
            row=conn.execute('''INSERT INTO aimeal_home.inventory
                (fridge_id,name,display_name,amount,unit,expiry,storage_method)
                VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
                (fridge_id,payload.ingredient_name,payload.name,Decimal(str(payload.amount)),
                 payload.unit,payload.expires_on,_STORAGE_DB_VALUES[payload.storage_method])).fetchone()
            lot_ids.append(row['id'])
            registered.append({'receipt_line_id':item.receipt_line_id,
                'ingredient_name':payload.ingredient_name,'display_name':payload.name,
                'quantity':float(payload.amount),'unit':payload.unit})
        record_registration(conn,fridge_id,user_id,receipt_id,registered,lot_ids)
        # Commit line status with stock and activity, before any outer save/retry.
        conn.execute('''UPDATE public.receipt_lines SET fridge_status='sent_to_fridge',to_fridge=true
            WHERE receipt_id=%s AND fridge_id=%s AND id=ANY(%s::bigint[])''',
            (receipt_id,fridge_id,[item.receipt_line_id for item in items]))
