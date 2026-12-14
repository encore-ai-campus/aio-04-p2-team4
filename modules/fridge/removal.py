"""삭제 사유·재고·활동·통계 이력을 같은 트랜잭션에 저장합니다."""
import json
from decimal import Decimal

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from shared.database import current_user_id
from shared.home_activity.common import now

LABELS = {'use': '사용 완료', 'discard': '폐기', 'correction': '잘못 등록'}


def removal_signature(fridge, ids, amount, reason):
    if reason not in LABELS or not ids or len(set(ids)) != len(ids):
        raise HTTPException(422, '삭제할 재료와 사유를 확인해 주세요.')
    return json.dumps({'fridge': str(fridge), 'ids': sorted(map(str, ids)),
                       'amount': str(Decimal(str(amount)).normalize()) if amount is not None else None,
                       'reason': reason}, sort_keys=True)


def remove_from_db(store, ids, amount, reason, request_id):
    with store._conn() as (conn, fridge):
        user = str(current_user_id())
        signature = removal_signature(fridge, ids, amount, reason)
        key = 'fridge-remove:' + str(request_id)
        member = conn.execute('''select f.id from public.fridges f where f.id=%s and f.use_yn
            and exists(select 1 from public.fridge_members m where m.fridge_id=f.id
                       and m.user_id=%s and m.use_yn) for update of f''', (fridge, user)).fetchone()
        if member is None:
            raise HTTPException(403, '이 냉장고에 접근할 수 없습니다.')
        previous = conn.execute('select signature from public.operations where user_id=%s and key=%s',
                                (user, key)).fetchone()
        if previous and previous['signature'] != signature:
            raise HTTPException(409, '이미 다른 삭제 내용에 사용한 요청입니다. 다시 확인해 주세요.')
        if not previous:
            rows = conn.execute('''select id,name,display_name,amount,unit from aimeal_home.inventory
                where fridge_id=%s and id=any(%s)''', (fridge, ids)).fetchall()
            if len(rows) != len(ids):
                raise HTTPException(409, '재고가 변경됐어요. 냉장고를 새로고침해 주세요.')
            ingredients = []
            for row in rows:
                available = row['amount']
                used = available if amount is None else Decimal(str(amount))
                if amount is not None and (len(ids) != 1 or available is None or used > available or used <= 0):
                    raise HTTPException(409, '삭제할 수량이 남은 수량과 맞지 않아요.')
                if amount is None or used == available:
                    conn.execute('delete from aimeal_home.inventory where id=%s and fridge_id=%s', (row['id'], fridge))
                else:
                    conn.execute('update aimeal_home.inventory set amount=%s where id=%s and fridge_id=%s',
                                 (available-used, row['id'], fridge))
                ingredients.append({'name': row['name'], 'amount': float(used) if used is not None else None,
                                    'unit': row['unit'] or '-', 'inventoryId': str(row['id'])})
            timestamp = now()
            metadata = {'event': 'fridge_removal', 'reason': reason, 'eventKey': key,
                        'usedIngredients': ingredients, 'requestId': str(request_id)}
            if reason == 'correction':
                conn.execute('select aimeal_private.record_inventory_usage(%s,%s,%s,%s,%s,%s,NULL,%s)',
                             (fridge, user, key, reason, timestamp, Jsonb(ingredients), Jsonb(metadata)))
            else:
                names = ', '.join(row['display_name'] or row['name'] for row in rows)
                detail = ', '.join(f"{i['name']} {i['amount'] if i['amount'] is not None else '수량 미상'}{i['unit']}" for i in ingredients)
                conn.execute('''insert into public.activities
                    (fridge_id,actor_id,type,label,detail,source,occurred_at,created_at,metadata)
                    values(%s,%s,%s,%s,%s,'냉장고 삭제',%s,%s,%s)''',
                    (fridge, user, reason, names+' '+LABELS[reason], detail, timestamp, timestamp, Jsonb(metadata)))
            conn.execute('insert into public.operations(user_id,key,signature,response) values(%s,%s,%s,%s)',
                         (user, key, signature, '{}'))
        rows = conn.execute('''select id,name,display_name,amount,unit,expiry,notes,storage_method
            from aimeal_home.inventory where fridge_id=%s order by expiry nulls last,name,created_at''', (fridge,)).fetchall()
        return [store._item(row) for row in rows]
