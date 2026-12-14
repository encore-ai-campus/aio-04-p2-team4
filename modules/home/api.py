"""차유진: main-page shortcuts, real-data conversation and image upload.

The host supplies db/uid/fid, response helpers, data_dir and recommend_recipes().
"""
from shared import llm  # 냉장고 AI: Gemini→Groq (레시피만 OpenAI)
import base64
import io
import json
import re
import secrets
from modules.home.ai import reply_with_context
from modules.home.chat_inventory import plan_inventory_chat, commit_inventory_plan, consume_action, hydrate_action, ensure_expiry_question_action, conversation_actions
from shared.home_activity.common import Problem, require, text_field, now, encode, transaction
from modules.home.conversations import (parse_conversation_id, owned_conversation,
    latest_conversation, create_conversation, conversation_list, delete_conversation)
from modules.recipes.integration import is_recipe_question, recipe_answer
from modules.agent.entrypoints import home_read_answer
from modules.agent.commerce import commerce_answer, commit_commerce_plan, resolve_action, resolve_choice

SHORTCUTS={"share","budget","fridge","shopping","recipes","timeline","receipt"}

class MainAPI:
    def save_shortcuts(self):
        db,b=self.db,self.body
        slots=b.get('slots')
        require(isinstance(slots,list) and len(slots)==5,'바로가기는 다섯 칸이어야 합니다.')
        require(all(x is None or isinstance(x,str) and x in SHORTCUTS for x in slots),'지원하지 않는 바로가기입니다.')
        actual=[x for x in slots if x is not None]
        require(len(actual)==len(set(actual)),'같은 바로가기를 중복으로 설정할 수 없습니다.')
        db.execute('UPDATE users SET shortcuts=%s WHERE id=%s',(encode(slots),self.uid))
        return self.json({'ok':True})

    def list_messages(self):
        cid=parse_conversation_id(self.query.get('conversationId'))
        if not cid:
            conversation=latest_conversation(self.db,self.uid,self.fid)
            if not conversation:
                return self.json({'items':[],'conversationId':None})
            cid=conversation['id']
        # 대화 확인·메시지·냉장고 작업 기록을 한 번에 보내고 함께 받는다 (예전: 작업 메시지마다 1번씩 왕복)
        with self.db.connection.pipeline():
            q_conversation=self.db.execute('SELECT * FROM conversations WHERE id=%s AND user_id=%s AND fridge_id=%s',(cid,self.uid,self.fid))
            q_messages=self.db.execute('SELECT id,role,content,created_at FROM messages WHERE user_id=%s AND fridge_id=%s AND conversation_id=%s ORDER BY id',(self.uid,self.fid,cid))
            q_actions=conversation_actions(self.db,self.uid,self.fid,cid)
        conversation=q_conversation.fetchone()
        require(conversation is not None,'대화를 찾을 수 없거나 접근 권한이 없습니다.',404,'CONVERSATION_NOT_FOUND')
        rows=q_messages.fetchall()
        actions={str(row['id']):row for row in q_actions}
        return self.json({'items':[dict(row,content=hydrate_action(self.db,self.uid,self.fid,conversation['id'],row['content'],actions)) if row['role']=='assistant' else dict(row) for row in rows],'conversationId':conversation['id'],'title':conversation['title']})

    def delete_messages(self):
        cid=parse_conversation_id(self.body.get('conversationId'))
        with transaction(self.db):
            if cid:
                delete_conversation(self.db,self.uid,self.fid,cid)
            else:
                # Preserve the previous API's explicit bulk-delete semantics.
                self.db.execute('UPDATE chat_requests SET result=%s WHERE user_id=%s AND fridge_id=%s',('{"deleted":true}',self.uid,self.fid))
                self.db.execute('DELETE FROM messages WHERE user_id=%s AND fridge_id=%s',(self.uid,self.fid))
                self.db.execute('DELETE FROM conversations WHERE user_id=%s AND fridge_id=%s',(self.uid,self.fid))
        return self.json({'ok':True})

    def list_conversations(self):
        return self.json({'items':conversation_list(self.db,self.uid,self.fid)})

    def create_conversation(self):
        with transaction(self.db):
            cid=create_conversation(self.db,self.uid,self.fid)
        return self.json({'id':cid,'title':'새 대화'},201)

    def delete_conversation(self,cid):
        with transaction(self.db):
            if 'createdAt' in self.body:
                expected=self.body['createdAt']; require(isinstance(expected,str),'대화의 생성 시각을 확인해 주세요.')
                row=owned_conversation(self.db,self.uid,self.fid,parse_conversation_id(cid))
                require(row['created_at']==expected,'확인한 대화와 현재 대화가 달라요. 목록을 새로고침한 뒤 다시 확인해 주세요.',409)
            delete_conversation(self.db,self.uid,self.fid,parse_conversation_id(cid))
        return self.json({'ok':True})

    def prepare_chat(self):
        query = text_field(self.body,'message',500)
        cid = parse_conversation_id(self.body.get('conversationId'))
        new = self.body.get('newConversation',False)
        require(isinstance(new,bool),'새 대화 설정을 확인해 주세요.')
        require(not (cid and new),'기존 대화와 새 대화를 동시에 선택할 수 없습니다.')
        conversation = owned_conversation(self.db,self.uid,self.fid,cid) if cid else (None if new else latest_conversation(self.db,self.uid,self.fid))
        cid = conversation['id'] if conversation else None
        result = {'text':'현재 냉장고 재료와 요리, 재료 등록·수정·삭제에 관해 물어보세요.','engine':'local','matches':[]}
        if re.search('활동|기록',query):
            result.update(text='활동기록에서 등록·조리·폐기 기록을 날짜별로 확인할 수 있어요.',panel='timeline',label='활동 기록 열기')
        if not llm.enabled():
            result['notice']='AI 연결 설정이 없어 기본 안내를 표시합니다.'
        return query,cid,result

    def chat(self):
        query,cid,result=self.prepare_chat()
        db,fid=self.db,self.fid
        self.chat_surface=self.body.get('surface','home')
        read_result=commerce_answer(self,query,cid)
        if read_result is None: read_result=home_read_answer(self,query,cid)
        if read_result is not None:
            result=read_result
        elif is_recipe_question(query):
            result=recipe_answer(self.recommend_recipes(query,include_metadata=True))
        else:
            planned=plan_inventory_chat(db,self.uid,fid,cid,query)
            result=planned if planned is not None else reply_with_context(db,self.uid,fid,cid,query,result,self.recommend_recipes(query))
        if read_result is None:
            result=ensure_expiry_question_action(db,self.uid,fid,cid,query,result)
        with transaction(db):
            if cid:
                conversation=owned_conversation(db,self.uid,fid,cid)
            else:
                cid=create_conversation(db,self.uid,fid)
                conversation=owned_conversation(db,self.uid,fid,cid)
            title=conversation['title']
            if not db.execute('SELECT 1 FROM messages WHERE conversation_id=%s LIMIT 1',(cid,)).fetchone():
                title=' '.join(query.split())[:40]
            at=now()
            result=commit_inventory_plan(db,self.uid,fid,cid,result,self.inventory_values)
            result=commit_commerce_plan(db,self.uid,fid,cid,result,self.body.get('requestId'))
            result.update(conversationId=cid,conversationTitle=title)
            db.execute('INSERT INTO messages(user_id,fridge_id,conversation_id,role,content,created_at) VALUES(%s,%s,%s,%s,%s,%s)',(self.uid,fid,cid,'user',query,at))
            db.execute('INSERT INTO messages(user_id,fridge_id,conversation_id,role,content,created_at) VALUES(%s,%s,%s,%s,%s,%s)',(self.uid,fid,cid,'assistant',encode(result),at))
            db.execute('UPDATE conversations SET title=%s,updated_at=%s WHERE id=%s',(title,at,cid))
        return self.json(result)

    def choose_domain_action(self,cid,aid):
        cid=parse_conversation_id(cid)
        with transaction(self.db):
            self.member(self.fid)
            result=(resolve_choice(self.db,self.uid,self.fid,cid,aid,self.body.get('itemId')) if self.body.get('choice')=='target'
                    else resolve_action(self.db,self.uid,self.fid,cid,aid,self.body.get('choice')))
            result.update(conversationId=cid)
            at=now()
            # One saved result per action, even when a response was lost.
            marker='domain-action:'+aid
            existing=self.db.execute("SELECT 1 FROM messages WHERE user_id=%s AND fridge_id=%s AND conversation_id=%s AND role='assistant' AND content LIKE %s",(self.uid,self.fid,cid,'%'+marker+'%')).fetchone()
            if not existing:
                result['actionResultId']=marker
                selection={'confirm':'확인하고 반영','target':'품목 선택'}.get(self.body.get('choice'),'요청 취소')
                for role,content in [('user',selection),('assistant',encode(result))]:
                    self.db.execute('INSERT INTO messages(user_id,fridge_id,conversation_id,role,content,created_at) VALUES(%s,%s,%s,%s,%s,%s)',(self.uid,self.fid,cid,role,content,at))
                self.db.execute('UPDATE conversations SET updated_at=%s WHERE id=%s',(at,cid))
        return self.json(result)

    def choose_chat_inventory_expiry(self,cid,aid):
        cid=parse_conversation_id(cid)
        with transaction(self.db):
            owned_conversation(self.db,self.uid,self.fid,cid)
            action=self.db.execute('SELECT status FROM chat_inventory_actions WHERE id=%s AND user_id=%s AND fridge_id=%s AND conversation_id=%s',(aid,self.uid,self.fid,cid)).fetchone()
            result=consume_action(self.db,self.uid,self.fid,cid,aid,self.body,self.inventory_values)
            if action and action['status'] in ('pending','needs_quantity','needs_target','needs_amount','confirm_delete','needs_details'):
                at=now()
                result.update(conversationId=cid)
                selection={'target':'재료 선택','amount':'수량 변경','confirm':'삭제 확인','cancel':'작업 취소'}.get(self.body.get('choice')) if result.get('inventoryAction',{}).get('kind') else None
                selection=selection or '소비기한 선택: '+{'today':'오늘','days_3':'3일 후','days_5':'5일 후','days_7':'7일 후','days_14':'14일 후','days_21':'21일 후','none':'미등록','cancel':'등록 취소','date':self.body.get('expiry','')}.get(self.body.get('choice'),'')
                self.db.execute('INSERT INTO messages(user_id,fridge_id,conversation_id,role,content,created_at) VALUES(%s,%s,%s,%s,%s,%s)',(self.uid,self.fid,cid,'user',selection,at))
                self.db.execute('INSERT INTO messages(user_id,fridge_id,conversation_id,role,content,created_at) VALUES(%s,%s,%s,%s,%s,%s)',(self.uid,self.fid,cid,'assistant',encode(result),at))
                self.db.execute('UPDATE conversations SET updated_at=%s WHERE id=%s',(at,cid))
        return self.json(dict(result,conversationId=cid))

    def restore_chat_expiry_question(self,cid):
        """Bind a legacy date question to verified registration data; never save stock."""
        cid=parse_conversation_id(cid)
        owned_conversation(self.db,self.uid,self.fid,cid)
        mid=self.body.get('messageId')
        require(type(mid) is int and mid>0,'답변 ID를 확인해 주세요.')
        def target():
            row=self.db.execute('SELECT * FROM messages WHERE id=%s AND user_id=%s AND fridge_id=%s AND conversation_id=%s AND role=%s',(mid,self.uid,self.fid,cid,'assistant')).fetchone()
            require(row is not None,'답변을 찾을 수 없습니다.',404)
            latest=self.db.execute('SELECT id FROM messages WHERE conversation_id=%s ORDER BY id DESC LIMIT 1',(cid,)).fetchone()
            return row if latest and latest['id']==mid else None
        row=target()
        if row is None: return self.json({'answer':None})
        try: saved=json.loads(row['content'])
        except (ValueError,TypeError): return self.json({'answer':None})
        if not isinstance(saved,dict) or saved.get('status') in ('generating','stopped','interrupted'): return self.json({'answer':None})
        if saved.get('inventoryAction') or saved.get('registrationError'): return self.json({'answer':json.loads(hydrate_action(self.db,self.uid,self.fid,cid,row['content']))})
        query=self.db.execute("SELECT content FROM messages WHERE conversation_id=%s AND user_id=%s AND fridge_id=%s AND role='user' AND id<%s ORDER BY id DESC LIMIT 1",(cid,self.uid,self.fid,mid)).fetchone()
        if not query: return self.json({'answer':None})
        answer=ensure_expiry_question_action(self.db,self.uid,self.fid,cid,query['content'],saved)
        if not answer.get('_inventoryPlan') and not answer.get('inventoryAction') and not answer.get('registrationError'): return self.json({'answer':None})
        plan=answer.get('_inventoryPlan')
        if plan and (plan.get('kind')!='new' or not any(item['expiry']=='missing' or item['amount'] is None for item in plan['items'])):
            return self.json({'answer':None})
        with transaction(self.db):
            row=target()
            if row is None: return self.json({'answer':None})
            current=json.loads(row['content'])
            if current.get('inventoryAction'):
                return self.json({'answer':json.loads(hydrate_action(self.db,self.uid,self.fid,cid,row['content']))})
            answer=commit_inventory_plan(self.db,self.uid,self.fid,cid,dict(answer),self.inventory_values)
            require(not answer.get('inventoryChanged'),'선택 전에는 재료를 등록할 수 없습니다.',409)
            for key in ('requestId','conversationTitle','status'):
                if key in saved: answer[key]=saved[key]
            answer['conversationId']=cid
            self.db.execute('UPDATE messages SET content=%s WHERE id=%s',(encode(answer),mid))
            self.db.execute('UPDATE chat_requests SET result=%s WHERE user_id=%s AND fridge_id=%s AND assistant_message_id=%s',(encode(answer),self.uid,self.fid,mid))
        return self.json({'answer':answer})


    def upload(self):
        data=text_field(self.body,'data',11500000)
        match=re.fullmatch(r'data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=\r\n]+)',data)
        require(match is not None,'PNG·JPEG·WebP 이미지를 선택해 주세요.')
        try: raw=base64.b64decode(match[2],validate=True)
        except ValueError: raise Problem(400,'이미지 데이터를 확인해 주세요.')
        require(0<len(raw)<=8*1024*1024,'이미지는 8MB 이하여야 합니다.',413)
        kind=match[1]
        valid=(kind=='png' and raw.startswith(b'\x89PNG\r\n\x1a\n')) or (kind=='jpeg' and raw.startswith(b'\xff\xd8\xff')) or (kind=='webp' and raw.startswith(b'RIFF') and raw[8:12]==b'WEBP')
        require(valid,'이미지 형식이 올바르지 않습니다.')
        from modules.home.ocr import read_image
        read_image(io.BytesIO(raw))
        count=self.db.execute('SELECT count(*) FROM uploads WHERE user_id=%s',(self.uid,)).fetchone()[0]
        require(count<500,'업로드 한도를 초과했습니다.',413)
        uid=secrets.token_hex(16); filename=uid+'.'+kind
        (self.data_dir/'uploads'/filename).write_bytes(raw)
        self.db.execute('INSERT INTO uploads(id,user_id,filename,mime,created_at) VALUES(%s,%s,%s,%s,%s)',(uid,self.uid,filename,'image/'+kind,now()))
        return self.json({'id':uid,'url':'/api/home/uploads/'+uid},201)

