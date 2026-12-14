"""Read-only domain integration points and validation used by chat/photo imports.

Team domain services can provide recipes through app.state.home_recipe_provider.
No demo recipe catalog, account CRUD or inventory-management screen lives here.
"""
import json
import re
from datetime import date
from time import monotonic
from shared.home_activity.common import Problem, require, text_field, number, today
from modules.activity.repository import public_activities, recent_activities
from modules.home.notifications import read_keys, notification_fields
from modules.shopping.home_link import month_budget, pending_shopping

UNITS = {'개','모','팩','단','병','통','봉지','상자','캔','g','mL'}
GROUPS = {'produce','meat','seafood','dairy','pantry','other'}

def parse_date(value, optional=False):
    if optional and not value:
        return None
    try:
        require(isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value), '날짜 형식을 확인해 주세요.')
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise Problem(400, '올바른 날짜를 입력해 주세요.')

def month_value(value):
    require(isinstance(value, str) and re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', value), '월 형식을 확인해 주세요.')
    return value

def category(name):
    for group, pattern in [('produce','토마토|대파|양파|감자|당근|호박|배추|상추|오이|마늘|버섯|시금치|사과|바나나'),('meat','소고기|돼지|삼겹|닭|오리|한우'),('seafood','연어|고등어|새우|오징어|멸치|조개|미역'),('dairy','달걀|계란|우유|치즈|요거트|버터'),('pantry','두부|햄|어묵|라면|파스타|간장|된장|고추장')]:
        if re.search(pattern, name):
            return group
    return 'other'

def ingredient(body):
    name = text_field(body, 'name', 40)
    name = '달걀' if name == '계란' else name
    amount = number(body, 'amount', .001, 999999)
    unit = body.get('unit', '개')
    require(unit in UNITS, '지원하지 않는 단위입니다.')
    group = body.get('group') or category(name)
    require(group in GROUPS, '지원하지 않는 분류입니다.')
    return name, amount, unit, group, parse_date(body.get('expiry'), optional=True)


_TABLE_MEMORY_SECONDS = 300  # 표가 있는지는 거의 안 바뀌어 5분 기억 (요청마다 DB 왕복 반복 방지)
_table_memory = {}

def has_table(db, name):
    remembered = _table_memory.get(name)
    if remembered and remembered[1] > monotonic():
        return remembered[0]
    found = bool(db.execute('SELECT to_regclass(%s)', (name,)).fetchone()[0])
    _table_memory[name] = (found, monotonic() + _TABLE_MEMORY_SECONDS)
    return found

def optional_rows(db, table, query, parameters=()):
    return list(db.execute(query, parameters)) if has_table(db, table) else []

def profile_data(user):
    value = user.get('profile') or {}
    return value if isinstance(value, dict) else json.loads(value)

def shortcuts(user):
    value = user.get('shortcuts') or '[null,null,null,null,null]'
    return value if isinstance(value, list) else json.loads(value)

def ai_context(db, uid, fid, recipes):
    month = today().strftime('%Y-%m')
    # 장보기·예산은 정민님 aimeal 표에서 (예전 데모 표 이름 shopping·budgets·expenses는 Supabase에 없음)
    shopping = pending_shopping(db, fid, 100)
    budget_info = month_budget(db, fid, month)
    inventory = list(db.execute('SELECT name,amount,unit,expiry FROM inventory WHERE fridge_id=%s AND amount>0 ORDER BY expiry IS NULL,expiry,id', (fid,)))
    profiles = db.execute("SELECT u.* FROM users u JOIN members m ON m.user_id=u.id WHERE m.fridge_id=%s", (fid,))
    preferences = []
    for user in profiles:
        data = profile_data(user)
        if user['id'] == uid or data.get('shared') is True:
            preferences.append({key:data.get(key,'') for key in ('allergy','diet')})
    return {'today':today().isoformat(), 'inventory':[dict(r) for r in inventory[:100]], 'inventoryCount':len(inventory),
        'shopping':shopping[:30], 'shoppingCount':len(shopping),
        'budget':budget_info,
        'preferences':preferences, 'recentActivities':[dict(r) for r in recent_activities(db,fid,5)],
        'recipes':[{key:r[key] for key in ('id','name','time','ingredients','steps','missing') if key in r} for r in recipes[:5]],
        'scope':'현재 냉장고만 참고합니다. 미연결 도메인의 null 값은 정보 없음이며 0으로 추측하지 않습니다. 목록은 일부일 수 있습니다.'}

def shopping_and_budget(db, fid):
    """홈 첫 화면에 필요한 장보기 '살 것' 목록과 이번 달 예산 (정민님 장보기·가계부 표에서)"""
    return pending_shopping(db, fid), month_budget(db, fid, today().strftime('%Y-%m'))['amount']

def snapshot(handler):
    db, uid, fid = handler.db, handler.uid, handler.fid
    # 서로 결과가 필요 없는 질의 6개를 한 번에 보내고 결과를 함께 받는다 (차례로 보내면 왕복 6번)
    with db.connection.pipeline():
        q_user = db.execute('SELECT * FROM users WHERE id=%s',(uid,))
        q_seen = db.execute('SELECT notification_key FROM notification_reads WHERE user_id=%s',(uid,))
        q_inventory = db.execute('SELECT * FROM inventory WHERE fridge_id=%s ORDER BY expiry IS NULL,expiry,id',(fid,))
        q_timeline = db.execute("SELECT a.*,u.name actor FROM activities a JOIN users u ON a.actor_id=u.id "
                                "WHERE fridge_id=%s ORDER BY occurred_at DESC,a.id DESC LIMIT %s",(fid,30))
        q_fridge = db.execute('SELECT * FROM fridges WHERE id=%s',(fid,))
        q_member = db.execute('SELECT * FROM members WHERE fridge_id=%s AND user_id=%s',(fid,uid))
    user = q_user.fetchone()
    require(user is not None,'프로필을 먼저 등록해 주세요.',409)
    member = q_member.fetchone()
    require(member is not None,'이 냉장고에 접근할 수 없습니다.',403,'FORBIDDEN')
    profile = profile_data(user)
    seen = {row[0] for row in q_seen}
    inventory = [dict(row,name=row.get('display_name') or row['name'],group=row['category'], days=(date.fromisoformat(row['expiry'])-today()).days if row['expiry'] else None,
        **notification_fields('ingredient',row,seen)) for row in q_inventory]
    timeline = public_activities(q_timeline,db,fid)
    fridge = dict(q_fridge.fetchone())
    shopping, budget = shopping_and_budget(db, fid)
    recipes = handler.recommend_recipes()
    return {'profile':user['name'],'person':{'name':user['name'],**profile},'inventory':inventory,
        'shortcutSlots':shortcuts(user),'catalog':recipes, 'recommendations':recipes,
        'timeline':timeline,'consumptions':[], 'shopping':shopping, 'budget':budget,
        'members':[], 'month':today().strftime('%Y-%m'), 'userId':uid,
        'fridge':fridge,'role':member['role']}

def write_inventory(db, statement, parameters, uid):
    if statement.startswith('INSERT INTO inventory('):
        prefix, values = statement.split(' VALUES(',1)
        statement = prefix[:-1]+',created_by,updated_by) VALUES('+values[:-1]+',%s,%s)'
        parameters = (*parameters,uid,uid)
    elif statement.startswith('UPDATE inventory SET '):
        prefix, suffix = statement.split(' WHERE ',1)
        count = prefix.count('%s')
        statement = prefix+',updated_by=%s,updated_at=now() WHERE '+suffix
        parameters = (*parameters[:count],uid,*parameters[count:])
    return db.execute(statement,parameters)
