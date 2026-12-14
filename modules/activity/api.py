"""차유진: activity query/filter/cursor and manual-record API handlers.

The transport calls these only after authentication and fridge membership checks.
"""
import base64
import json
import re
from datetime import datetime, timedelta
from shared.home_activity.common import UTC, KST, Problem, require, text_field, now, encode, transaction
from modules.activity.repository import activity, public_activities

TYPES={"register","cook","shopping","discard","use"}

class ActivityAPI:
    def delete_activity(self,aid):
        """Delete one shared log entry, without undoing its originating operation."""
        with transaction(self.db):
            self.member(self.fid)
            row=self.db.execute('SELECT id,created_at FROM activities WHERE id=%s AND fridge_id=%s',(aid,self.fid)).fetchone()
            require(row is not None,'이미 삭제되었거나 찾을 수 없는 활동 기록입니다.',404)
            expected=self.body.get('createdAt')
            require(isinstance(expected,str),'삭제할 기록의 생성 시각을 확인해 주세요.')
            require(expected==row['created_at'],'확인한 기록과 현재 기록이 달라요. 새로고침 후 다시 확인해 주세요.',409)
            self.db.execute('DELETE FROM activities WHERE id=%s AND fridge_id=%s',(aid,self.fid))
        return self.json({'ok':True,'id':aid})

    def activities(self):
        clauses=['a.fridge_id=%s']; args=[self.fid]
        month=self.query.get('month')
        if month is not None:
            require(isinstance(month,str) and re.fullmatch(r'\d{4}-\d{2}',month),'조회 월은 YYYY-MM 형식이어야 합니다.')
            try:
                year,number=map(int,month.split('-'))
                require(2000<=year<=9998,'조회 연도는 2000~9998년입니다.')
                start=datetime(year,number,1,tzinfo=KST)
                end=datetime(year+1,1,1,tzinfo=KST) if number==12 else datetime(year,number+1,1,tzinfo=KST)
            except ValueError: raise Problem(400,'조회 월을 확인해 주세요.') from None
            clauses.extend(['a.occurred_at>=%s','a.occurred_at<%s'])
            args.extend([start.astimezone(UTC).isoformat(timespec='microseconds'),end.astimezone(UTC).isoformat(timespec='microseconds')])
        kind=self.query.get('type')
        if kind:
            require(kind in TYPES,'활동 종류를 확인해 주세요.')
            clauses.append('a.type=%s'); args.append(kind)
        cursor=self.query.get('cursor')
        if cursor:
            try:
                at,aid=json.loads(base64.urlsafe_b64decode(cursor.encode()))
                require(isinstance(at,str) and isinstance(aid,int),'목록 커서가 잘못되었습니다.')
            except Exception: raise Problem(400,'목록 커서가 잘못되었습니다.')
            clauses.append('(a.occurred_at<%s OR (a.occurred_at=%s AND a.id<%s))'); args.extend([at,at,aid])
        try: limit=int(self.query.get('limit',30))
        except ValueError: raise Problem(400,'조회 개수를 확인해 주세요.')
        require(1<=limit<=100,'조회 개수는 1~100입니다.')
        rows=self.db.execute('SELECT a.*,u.name actor FROM activities a JOIN users u ON a.actor_id=u.id WHERE '+' AND '.join(clauses)+' ORDER BY a.occurred_at DESC,a.id DESC LIMIT %s',(*args,limit+1)).fetchall()
        items=public_activities(rows[:limit],self.db,self.fid)
        next_cursor=base64.urlsafe_b64encode(encode([items[-1]['occurred_at'],items[-1]['id']]).encode()).decode() if len(rows)>limit else None
        return self.json({'items':items,'nextCursor':next_cursor})


    def create_activity(self):
        db,b,fid,route=self.db,self.body,self.fid,self.route
        kind=b.get('type'); require(kind in TYPES,'활동 종류를 확인해 주세요.')
        label=text_field(b,'label',80); detail=text_field(b,'detail',200,False)
        reason=text_field(b,'reason',120,kind=='discard')
        raw=b.get('timestamp',now())
        try:
            timestamp=datetime.fromisoformat(raw.replace('Z','+00:00'))
            require(timestamp.tzinfo is not None,'시간대가 포함된 시각을 입력해 주세요.')
            require(datetime(2000,1,1,tzinfo=UTC)<=timestamp<=datetime.now(UTC)+timedelta(minutes=5),'2000년 이후의 과거 또는 현재 시각을 입력해 주세요.')
        except (ValueError,AttributeError): raise Problem(400,'기록 시각을 확인해 주세요.')
        if kind=='discard': detail=' · '.join(filter(None,[detail,'폐기 사유: '+reason]))
        key=self.headers.get('Idempotency-Key','')
        require(not key or 8<=len(key)<=120,'중복 방지 키를 확인해 주세요.')
        signature=route+'|'+encode(b)
        with transaction(db):
            operation=db.execute('SELECT * FROM operations WHERE user_id=%s AND key=%s',(self.uid,key)).fetchone() if key else None
            if operation:
                require(operation['signature']==signature,'이미 저장한 요청입니다. 창을 다시 열어 새 기록을 작성해 주세요.',409)
                return self.json(json.loads(operation['response']),201)
            aid=activity(db,fid,self.uid,kind,label,detail,'직접 기록',timestamp.astimezone(UTC).isoformat(timespec='microseconds'))
            result={'id':aid}
            if key: db.execute('INSERT INTO operations VALUES(%s,%s,%s,%s)',(self.uid,key,signature,encode(result)))
        return self.json(result,201)
