"""Conversation ownership and queries shared by the main chat handlers."""
import re
from shared.home_activity.common import require, now


def parse_conversation_id(value):
    if value is None:
        return None
    require(not isinstance(value,bool) and isinstance(value,(str,int)) and re.fullmatch(r'[1-9][0-9]{0,17}',str(value)),'대화 ID를 확인해 주세요.')
    return int(value)


def owned_conversation(db,uid,fid,cid):
    row=db.execute('SELECT * FROM conversations WHERE id=%s AND user_id=%s AND fridge_id=%s',(cid,uid,fid)).fetchone()
    require(row is not None,'대화를 찾을 수 없거나 접근 권한이 없습니다.',404,'CONVERSATION_NOT_FOUND')
    return row


def latest_conversation(db,uid,fid):
    return db.execute('SELECT * FROM conversations WHERE user_id=%s AND fridge_id=%s ORDER BY updated_at DESC,id DESC LIMIT 1',(uid,fid)).fetchone()


def create_conversation(db,uid,fid,title='새 대화'):
    at=now()
    return db.execute('INSERT INTO conversations(user_id,fridge_id,title,created_at,updated_at) VALUES(%s,%s,%s,%s,%s)',(uid,fid,title,at,at)).inserted_id


def conversation_list(db,uid,fid):
    return [dict(row) for row in db.execute('SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id) "messageCount" FROM conversations c WHERE c.user_id=%s AND c.fridge_id=%s ORDER BY c.updated_at DESC,c.id DESC',(uid,fid))]


def delete_conversation(db,uid,fid,cid):
    owned_conversation(db,uid,fid,cid)
    db.execute('UPDATE chat_requests SET result=%s WHERE user_id=%s AND fridge_id=%s AND conversation_id=%s',('{"deleted":true}',uid,fid,cid))
    db.execute('DELETE FROM messages WHERE conversation_id=%s AND user_id=%s AND fridge_id=%s',(cid,uid,fid))
    db.execute('DELETE FROM conversations WHERE id=%s AND user_id=%s AND fridge_id=%s',(cid,uid,fid))
