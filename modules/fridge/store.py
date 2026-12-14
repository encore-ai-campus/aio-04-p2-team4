"""냉장고 재료 저장소.

- DB(.env의 DATABASE_URL)가 있으면 로그인한 사람의 냉장고 재고를 Supabase에 저장한다.
  홈과 같은 재고를 보도록 홈 연결 뷰 aimeal_home.inventory를 쓴다
  (database/migrations/20261209_home_link_before.sql: 팀 재료 기록 fridge_ingredients에 기록을 추가하는 방식).
  - 메모: 팀 테이블의 notes 한 칸(500자)에 줄바꿈으로 나눠 저장. 메모 id는 재료·순서·내용으로 만든다.
  - 분류(group): 팀 테이블에 칸이 없어 저장하지 않는다.
- DB가 없으면 예전처럼 서버 메모리에 저장한다(개발용).
"""
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4, uuid5
from types import SimpleNamespace
from copy import deepcopy
from threading import RLock
import hashlib
import json

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import TypeAdapter
from shared.home_activity.common import now
from shared.database import current_fridge, current_user_id, enabled, pooled

from .schemas import FridgeItem, FridgeItemCreate, FridgeItemUpdate, FridgeMemo

NOTES_LIMIT = 500
_MEMO_NAMESPACE = UUID("6f0b7f3e-5a7c-4d0e-9a51-6d1c1f0b2a10")
_STORAGE_DB_VALUES = {
    "frozen": "냉동보관",
    "refrigerated": "냉장보관",
    "room_temperature": "실온보관",
}
_STORAGE_API_VALUES = {value: key for key, value in _STORAGE_DB_VALUES.items()}
_REGISTRATION_RESPONSE = TypeAdapter(list[FridgeItem])


def saved_registration(operation, signature):
    if operation['signature']!=signature:
        raise HTTPException(409,'다른 등록 내용이나 냉장고에 사용한 중복 방지 키입니다. 이전 등록 결과를 먼저 확인해 주세요.')
    return _REGISTRATION_RESPONSE.validate_json(operation['response'])


def memo_list(item_id: UUID, notes: str | None) -> list[FridgeMemo]:
    lines = [line for line in (notes or "").split("\n") if line.strip()]
    return [FridgeMemo(id=uuid5(_MEMO_NAMESPACE, f"{item_id}:{i}:{text}"), text=text) for i, text in enumerate(lines)]


def memo_notes(memos: list[FridgeMemo]) -> str | None:
    notes = "\n".join(" ".join(m.text.split()) for m in memos)
    if len(notes) > NOTES_LIMIT:
        raise HTTPException(status_code=409, detail=f"메모는 재료마다 모두 합쳐 {NOTES_LIMIT}자까지 저장할 수 있어요.")
    return notes or None


class MemoryStore:
    def __init__(self) -> None:
        self.items: dict[UUID, FridgeItem] = {}
        self._registration_lock=RLock()
        self._operations={}

    def all(self) -> list[FridgeItem]:
        return list(self.items.values())

    def get(self, item_id: UUID) -> FridgeItem | None:
        return self.items.get(item_id)

    def create(self, payload: FridgeItemCreate) -> FridgeItem:
        item = FridgeItem(id=uuid4(), **payload.model_dump())
        self.items[item.id] = item
        return item

    def create_many(self, payloads: list[FridgeItemCreate]) -> list[FridgeItem]:
        return [self.create(payload) for payload in payloads]

    def register_once(self, payloads, key, signature):
        scope=(str(current_user_id()),key)
        with self._registration_lock:
            previous=self._operations.get(scope)
            if previous:return saved_registration(previous,signature)
            before=deepcopy(self.items)
            try:
                result=self.create_many(payloads)
                response=json.dumps([item.model_dump(mode='json') for item in result],ensure_ascii=False)
                self._operations[scope]={'signature':signature,'response':response}
            except BaseException:
                self.items=before
                raise
            return result

    def set_amount(self, item_id: UUID, amount: Decimal) -> None:
        self.items[item_id].amount = float(amount)

    def update(self, item_id: UUID, payload: FridgeItemUpdate) -> FridgeItem:
        item = self.get(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="식재료를 찾을 수 없습니다.")
        if payload.name is not None:
            item.name = payload.name
        item.amount = payload.amount
        item.expires_on = payload.expires_on
        if payload.unit is not None:
            item.unit = payload.unit
        if payload.storage_method is not None:
            item.storage_method = payload.storage_method
        return item

    def delete(self, item_id: UUID) -> None:
        del self.items[item_id]

    def remove_with_reason(self, ids, amount, reason, request_id):
        from .removal import removal_signature
        with self._registration_lock:
            signature = removal_signature('memory', ids, amount, reason)
            key = ('remove', str(request_id))
            previous = self._operations.get(key)
            if previous:
                if previous != signature:
                    raise HTTPException(409, '이미 다른 내용으로 처리한 삭제 요청입니다.')
                return self.all()
            if any(i not in self.items for i in ids):
                raise HTTPException(409, '재고가 변경됐어요. 다시 확인해 주세요.')
            if amount is not None and (len(ids) != 1 or amount <= 0 or amount > self.items[ids[0]].amount):
                raise HTTPException(409, '남아 있는 수량을 확인해 주세요.')
            for item_id in ids:
                item = self.items[item_id]
                if amount is None or amount == item.amount:
                    del self.items[item_id]
                else:
                    item.amount -= amount
            self._operations[key] = signature
            return self.all()

    def delete_many(self, item_ids: list[UUID]) -> None:
        for item_id in item_ids:
            self.items.pop(item_id, None)

    def set_memos(self, item_id: UUID, memos: list[FridgeMemo]) -> list[FridgeMemo]:
        self.items[item_id].memos = memos
        return memos


class DbStore:
    """로그인한 냉장고(shared.login_scope가 정함)의 현재 재고."""

    @contextmanager
    def _conn(self):
        fridge, user = current_fridge(), current_user_id()
        if fridge is None or user is None:
            raise HTTPException(status_code=401, detail="로그인이 필요해요.")
        # 기존 홈 재고 뷰 연결을 유지한다. scoped connection()의 aimeal_app 역할은
        # aimeal 전용으로, aimeal_home 뷰의 접근 권한을 갖고 있지 않다.
        with pooled() as conn:
            # 기록한 사람: 홈 연결 뷰의 트리거가 aimeal.actor_id를 씀 (이 트랜잭션 동안만)
            conn.execute("select set_config('aimeal.actor_id', %s, true)", (str(user),))
            yield conn, str(fridge)

    @staticmethod
    def _item(row: dict) -> FridgeItem:
        amount = row["amount"]
        return FridgeItem.model_construct(
            id=row["id"], name=row.get("display_name") or row["name"],
            ingredient_name=row["name"], unit=row["unit"] or "-",
            amount=float(amount) if amount is not None else 0.0,
            expires_on=date.fromisoformat(row['expiry']) if isinstance(row['expiry'],str) else row['expiry'],
            group=None, memos=memo_list(row["id"], row["notes"]),
            storage_method=_STORAGE_API_VALUES[row["storage_method"]],
        )

    def all(self) -> list[FridgeItem]:
        with self._conn() as (conn, fridge):
            rows = conn.execute("""select id, name, display_name, amount, unit, expiry, notes, storage_method from aimeal_home.inventory
                where fridge_id = %s order by expiry nulls last, name, created_at""", (fridge,)).fetchall()
        return [self._item(r) for r in rows]

    def get(self, item_id: UUID) -> FridgeItem | None:
        with self._conn() as (conn, fridge):
            row = conn.execute("""select id, name, display_name, amount, unit, expiry, notes, storage_method from aimeal_home.inventory
                where id = %s and fridge_id = %s""", (item_id, fridge)).fetchone()
        return self._item(row) if row else None

    def create(self, payload: FridgeItemCreate) -> FridgeItem:
        with self._conn() as (conn, fridge):
            return self._create(conn,fridge,payload)

    def create_many(self, payloads: list[FridgeItemCreate]) -> list[FridgeItem]:
        with self._conn() as (conn, fridge):
            return [self._create(conn,fridge,payload) for payload in payloads]

    def register_once(self, payloads, key, signature):
        with self._conn() as (conn, fridge):
            user=str(current_user_id())
            # Transaction-level lock works across workers. Scope is user+key,
            # also serializing a conflicting use on a different fridge/endpoint.
            lock=int.from_bytes(hashlib.sha256((user+'\0'+key).encode()).digest()[:8],'big',signed=True)
            conn.execute('SELECT pg_advisory_xact_lock(%s)',(lock,))
            previous=conn.execute('SELECT signature,response FROM public.operations WHERE user_id=%s AND key=%s',
                                  (user,key)).fetchone()
            if previous is not None:return saved_registration(previous,signature)
            result=[self._create(conn,fridge,payload) for payload in payloads]
            response=json.dumps([item.model_dump(mode='json') for item in result],ensure_ascii=False)
            conn.execute('INSERT INTO public.operations(user_id,key,signature,response) VALUES(%s,%s,%s,%s)',
                         (user,key,signature,response))
            return result

    def _create(self, conn, fridge, payload):
        row = conn.execute("""insert into aimeal_home.inventory (fridge_id, name, display_name, amount, unit, expiry, storage_method)
                values (%s, %s, %s, %s, %s, %s, %s)
                returning id, name, display_name, amount, unit, expiry, notes, storage_method""",
                (fridge, payload.ingredient_name or payload.name, payload.name if payload.ingredient_name else None,
                 Decimal(str(payload.amount)), payload.unit, payload.expires_on,
                 _STORAGE_DB_VALUES[payload.storage_method])).fetchone()
        # Reuse the shared activity statement on the SAME transaction.
        # Receipt/photo/chat registration have their own atomic writers and
        # do not call DbStore.create in DB mode, so they are not logged twice.
        from modules.activity.repository import activity
        from shared.home_activity.postgres import Result
        writer=SimpleNamespace(execute=lambda statement,params:Result(conn.execute(statement,params)))
        activity(writer,fridge,str(current_user_id()),'register',payload.name+' 재료를 등록했어요.',
                 f'{payload.amount:g}{payload.unit}','직접 등록',metadata={'inventoryId':str(row['id'])})
        return self._item(row)

    def set_amount(self, item_id: UUID, amount: Decimal) -> None:
        with self._conn() as (conn, fridge):
            conn.execute("update aimeal_home.inventory set amount = %s where id = %s and fridge_id = %s",
                         (amount, item_id, fridge))

    def consume_recipe(self, requirements, recipe_id: UUID, request_id: UUID) -> list[FridgeItem]:
        """One transaction for consumption and the automatic cooking activity."""
        from .service import plan_consumption
        with self._conn() as (conn, fridge):
            user = str(current_user_id())
            member = conn.execute("""select f.id from public.fridges f
                where f.id=%s and f.use_yn and exists (
                    select 1 from public.fridge_members m
                    where m.fridge_id=f.id and m.user_id=%s and m.use_yn)
                for update of f""", (fridge, user)).fetchone()
            if member is None:
                raise HTTPException(status_code=403, detail="이 냉장고에 접근할 수 없습니다.")
            recipe = conn.execute('select title from public.recipes where id=%s and use_yn', (recipe_id,)).fetchone()
            if recipe is None:
                raise HTTPException(status_code=404, detail="레시피를 찾을 수 없습니다.")
            previous = conn.execute("""select metadata from public.activities
                where fridge_id=%s and actor_id=%s and type='cook'
                  and metadata->>'requestId'=%s""", (fridge, user, str(request_id))).fetchone()
            if previous is None:
                # 활동을 삭제해도 통계 원본의 요청 ID가 재차감을 막습니다.
                previous = conn.execute('''select metadata from public.ingredient_usage_events
                    where fridge_id=%s and actor_id=%s and event_key=%s limit 1''',
                    (fridge, user, 'cook:'+str(request_id))).fetchone()
            signature = {'recipeId':str(recipe_id), 'usedIngredients':[r.model_dump() for r in requirements]}
            if previous and any(previous['metadata'].get(key) != value for key, value in signature.items()):
                raise HTTPException(status_code=409, detail="다른 조리 내용에 사용된 요청입니다. 다시 확인해 주세요.")
            rows = conn.execute("""select id, name, display_name, amount, unit, expiry, notes, storage_method
                from aimeal_home.inventory where fridge_id=%s""", (fridge,)).fetchall()
            if not previous:
                from .cooking import classify_stock,verify_requested_rows
                classifications=classify_stock(conn,recipe_id,rows)
                verify_requested_rows(rows,requirements,classifications)
                items = {row['id']:self._item(row) for row in rows if classifications[row['id']]=='ok'}
                changes = plan_consumption(items, requirements, today_kst())
                if changes is None:
                    raise HTTPException(status_code=409, detail="요리에 필요한 식재료의 수량이 부족합니다.")
                usage = []
                for item_id, remaining in changes.items():
                    original = next(row for row in rows if row['id'] == item_id)
                    consumed = Decimal(str(original['amount'])) - Decimal(str(remaining))
                    if consumed > 0:
                        usage.append({'name':original['name'], 'amount':float(consumed), 'unit':original['unit'] or '-'})
                    conn.execute('update aimeal_home.inventory set amount=%s where id=%s and fridge_id=%s',
                                 (remaining, item_id, fridge))
                timestamp = now()
                conn.execute("""insert into public.activities
                    (fridge_id,actor_id,type,label,detail,source,occurred_at,created_at,metadata)
                    values (%s,%s,'cook',%s,%s,%s,%s,%s,%s)""",
                    (fridge, user, f"{recipe['title']} 조리 완료",
                     ', '.join(f'{r.name} {r.amount:g}{r.unit}' for r in requirements), '레시피 조리 완료',
                     timestamp, timestamp, Jsonb(dict(signature, requestId=str(request_id), usageIngredients=usage))))
                rows = conn.execute("""select id, name, display_name, amount, unit, expiry, notes, storage_method
                    from aimeal_home.inventory where fridge_id=%s""", (fridge,)).fetchall()
        return [self._item(row) for row in rows]

    def cook_candidates(self, recipe_id: UUID) -> list[FridgeItem]:
        from .cooking import classify_stock
        with self._conn() as (conn, fridge):
            member=conn.execute('''select f.id from public.fridges f
                where f.id=%s and f.use_yn and exists (
                    select 1 from public.fridge_members m
                    where m.fridge_id=f.id and m.user_id=%s and m.use_yn)''',
                (fridge,str(current_user_id()))).fetchone()
            if member is None:raise HTTPException(403,'이 냉장고에 접근할 수 없습니다.')
            if conn.execute('select title from public.recipes where id=%s and use_yn',(recipe_id,)).fetchone() is None:
                raise HTTPException(404,'레시피를 찾을 수 없습니다.')
            rows=conn.execute('''select id, name, display_name, amount, unit, expiry, notes, storage_method
                from aimeal_home.inventory where fridge_id=%s''',(fridge,)).fetchall()
            classifications=classify_stock(conn,recipe_id,rows)
            items=[self._item(row) for row in rows if classifications[row['id']]=='ok']
            today=today_kst()
            return [item for item in items if item.amount>0 and (item.expires_on is None or item.expires_on>=today)]

    def update(self, item_id: UUID, payload: FridgeItemUpdate) -> FridgeItem:
        with self._conn() as (conn, fridge):
            if payload.unit is not None:
                member = conn.execute('''select f.id from public.fridges f where f.id=%s and f.use_yn
                    and exists(select 1 from public.fridge_members m where m.fridge_id=f.id
                               and m.user_id=%s and m.use_yn) for update of f''',
                    (fridge,str(current_user_id()))).fetchone()
                if member is None:
                    raise HTTPException(403,'이 냉장고에 접근할 수 없습니다.')
                original = conn.execute('''select id,name,display_name,unit,storage_method
                    from aimeal_home.inventory where id=%s and fridge_id=%s''',(item_id,fridge)).fetchone()
                if original is None:
                    raise HTTPException(404,'식재료를 찾을 수 없습니다.')
                if payload.unit != original['unit']:
                    # 원장은 같은 묶음의 단위를 고정합니다. 과거 사용량을 보존하기 위해
                    # 기존 묶음을 닫고 수정된 수량·단위의 새 묶음을 원자적으로 만듭니다.
                    name = original['name'] if original['display_name'] is not None else payload.name or original['name']
                    display = (payload.name or original['display_name']) if original['display_name'] is not None else None
                    memos = conn.execute('''select notes from public.fridge_ingredients_notes_by_lot
                        where fridge_id=%s and lot_id=%s''',(fridge,item_id)).fetchall()
                    conn.execute('delete from aimeal_home.inventory where id=%s and fridge_id=%s',(item_id,fridge))
                    created = conn.execute('''insert into aimeal_home.inventory
                        (fridge_id,name,display_name,amount,unit,expiry,storage_method)
                        values(%s,%s,%s,%s,%s,%s,%s) returning id''',
                        (fridge,name,display,Decimal(str(payload.amount)),payload.unit,payload.expires_on,
                         _STORAGE_DB_VALUES.get(payload.storage_method) or original['storage_method'])).fetchone()
                    for memo in memos:
                        conn.execute('''insert into public.fridge_ingredients_notes
                            (ingredient_id,fridge_id,created_by,notes) values(%s,%s,%s,%s)''',
                            (created['id'],fridge,str(current_user_id()),memo['notes']))
                    row = conn.execute('''select id,name,display_name,amount,unit,expiry,notes,storage_method
                        from aimeal_home.inventory where id=%s and fridge_id=%s''',(created['id'],fridge)).fetchone()
                    return self._item(row)
            row = conn.execute(
                """update aimeal_home.inventory set amount = %s, expiry = %s,
                   name = CASE WHEN display_name IS NULL THEN coalesce(%s, name) ELSE name END,
                   display_name = CASE WHEN display_name IS NULL THEN NULL ELSE coalesce(%s, display_name) END,
                   storage_method = coalesce(%s, storage_method), unit = coalesce(%s, unit)
                   where id = %s and fridge_id = %s
                   returning id, name, display_name, amount, unit, expiry, notes, storage_method""",
                (Decimal(str(payload.amount)), payload.expires_on, payload.name, payload.name,
                 _STORAGE_DB_VALUES.get(payload.storage_method), payload.unit, item_id, fridge),
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="식재료를 찾을 수 없습니다.")
        return self._item(row)

    def delete(self, item_id: UUID) -> None:
        self.delete_many([item_id])

    def remove_with_reason(self, ids, amount, reason, request_id):
        from .removal import remove_from_db
        return remove_from_db(self, ids, amount, reason, request_id)

    def delete_many(self, item_ids: list[UUID]) -> None:
        with self._conn() as (conn, fridge):
            # Read the view after acquiring the same lock as the stock ledger trigger.
            conn.execute("select 1 from public.fridges where id = %s for update", (fridge,))
            conn.execute("delete from aimeal_home.inventory where id = any(%s) and fridge_id = %s",
                         (item_ids, fridge))

    def set_memos(self, item_id: UUID, memos: list[FridgeMemo]) -> list[FridgeMemo]:
        notes = memo_notes(memos)
        with self._conn() as (conn, fridge):
            conn.execute("update aimeal_home.inventory set notes = %s where id = %s and fridge_id = %s",
                         (notes, item_id, fridge))
        return memo_list(item_id, notes)


_memory = MemoryStore()
_db = DbStore()


def store() -> MemoryStore | DbStore:
    return _db if enabled() else _memory


def today_kst() -> date:
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone(timedelta(hours=9))).date()
