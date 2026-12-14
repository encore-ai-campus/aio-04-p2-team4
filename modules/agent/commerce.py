"""One chat history, existing domain parsers, durable confirmation references.

Planning never changes stock, shopping quantities, expenses or budgets. Existing
rule-approved immediate commands are deferred to the home message transaction.
"""
import json
import re
import time
from dataclasses import asdict
from uuid import uuid4
from fastapi.encoders import jsonable_encoder
from shared import database, llm
from shared.home_activity.common import require, encode, Problem
from modules.home.conversations import owned_conversation
from modules.home.ai import conversation_history
from .state import AgentState,RequestContext,ToolName,Action,AgentFailure
from .tools import PlanningTool
from .runner import run
from .transactions import domain_transaction
from shared.chat_intent_policy import clear_interpretation, interpretation


def previous_answer(db,uid,fid,cid):
    if not cid: return {}
    rows=db.execute("SELECT content FROM messages WHERE user_id=%s AND fridge_id=%s AND conversation_id=%s AND role='assistant' ORDER BY id DESC LIMIT 20",(uid,fid,cid)).fetchall()
    for row in rows:
        try: value=json.loads(row['content'])
        except (TypeError,ValueError): continue
        if value.get('status')=='generating': continue
        return value
    return {}


def domain_for(query,previous,surface='home'):
    text=re.sub(r'[\s.!?]+','',query)
    if text in ('안녕','안녕하세요','고마워','고마워요','감사합니다'): return None
    # Explicit refrigerator/recipe requests retain their exact legacy path.
    if re.search(r'냉장고|소비기한|레시피|요리|식단',text): return None
    if re.search(r'장보기|장바구니|살것|살거|구매기록|구매내역|샀어|샀어요|구매했|구입했|사왔|사야|담았어|뭐사야',text): return 'shopping'
    if re.search(r'식비|가계부|예산|지출|환불|[0-9만원천백]+원.*(?:썼|사용|결제)|(?:썼|사용|결제).*[0-9만원천백]+원',text): return 'budget'
    if re.search(r'얼마.*(?:썼|남았)|(?:썼|남은|남았).*얼마',text): return 'budget'
    if previous.get('commerceDomain') and (previous.get('needs_clarification') or
            re.search(r'그거|그것|방금|아까|지난달|이번달|취소|확인',text) or text in ('응','네','예','해줘','아니요','그만')):
        return previous['commerceDomain']
    # A screen is a hint, never overrides an explicit unrelated user request.
    if surface in ('shopping','budget') and re.search(r'추가|담|샀|수량|보류|삭제|얼마|남았|기록|바꿔|수정',text): return surface
    return None


def commerce_answer(handler,query,cid=None):
    surface=getattr(handler,'chat_surface','home')
    previous=previous_answer(handler.db,handler.uid,handler.fid,cid)
    domain=domain_for(query,previous,surface)
    if not domain: return None
    context=RequestContext(str(handler.uid),str(handler.fid),'common_chat',cid)
    state=AgentState(context,query,(ToolName.COMMERCE,),intent=domain,
        cancelled=getattr(handler,'agent_cancelled',lambda:False))
    def plan(_):
        if state.cancelled(): raise RuntimeError('cancelled')
        action=previous.get('domainAction')
        compact=re.sub(r'[\s.!?]+','',query)
        if action and action.get('status')=='pending' and compact in ('응','네','예','확인','해줘','취소','취소해줘','아니요','그만'):
            return {'text':'요청을 확인하고 있어요.','commerceDomain':domain,'matches':[],
                '_commercePlan':{'kind':'resolve','actionId':action['id'],'choice':'cancel' if compact in ('취소','취소해줘','아니요','그만') else 'confirm'}}
        history=[llm.Turn(role=r['role'],text=r['content'][:500]) for r in conversation_history(handler.db,handler.uid,handler.fid,cid)[-6:]
                 if r['content'].strip()]
        effective=query
        targets=previous.get('commerceTargets',[])
        if len(targets)==1 and targets[0].get('name'):
            reference=f"거래 {targets[0]['id']}번" if domain=='budget' and targets[0].get('kind')=='expense' else targets[0]['name']
            effective=re.sub(r'그거|그것|저거',lambda _:reference,effective)
        with database.scoped(handler.uid,handler.fid):
            if domain=='budget':
                from modules.budget import agent
                clear_interpretation()
                result=agent.handle(effective,history) if llm.enabled() else agent.handle_by_rule(effective)
                answer={'text':result.message,'matches':[],'commerceDomain':domain,
                    'needs_clarification':result.status=='clarify','interpretation':interpretation()}
                if result.status=='confirmation':
                    with agent._lock:
                        pending=agent._pending.get(result.token)
                        require(pending is not None,'확인할 요청을 찾지 못했어요.',409)
                        proposal=jsonable_encoder(pending[1])
                    answer['_commercePlan']={'kind':'draft','domain':domain,'token':result.token,
                        'proposal':proposal,'expiresAt':time.time()+agent._ttl}
                if result.report: answer['report']=result.report
                return answer
            from modules.shopping.chat import chat
            from modules.shopping.llm_parser import interpret
            from modules.shopping.parser import parse_command
            try:
                command=interpret(effective,history) if llm.enabled() else parse_command(effective)
            except llm.LLMUnavailable: command=parse_command(effective)
            if state.cancelled(): raise RuntimeError('cancelled')
            # Only previews during generation; immediate rule writes run at commit.
            if command.engine=='rule' and command.intent in ('add','cart','update','hold','unhold'):
                return {'text':'요청을 확인하고 있어요.','commerceDomain':domain,'matches':[],
                    '_commercePlan':{'kind':'shopping_command','command':asdict(command)}}
            response=chat._run(command,None,None,confirmed=False)
            return shopping_answer(response,command)
    try:
        output=run(state,[PlanningTool(ToolName.COMMERCE,plan,lambda:handler.member(handler.fid))],
            fixed=Action(ToolName.COMMERCE.value),finalize=lambda s:s.results[ToolName.COMMERCE])
    except AgentFailure as error:
        raise Problem(error.status,error.message,error.code) from None
    return dict(output.final_response,engine='single-agent')


def shopping_answer(response,command=None):
    answer={'text':response.message,'matches':[],'commerceDomain':'shopping',
        'needs_clarification':response.status=='needs_clarification',
        'commerceTargets':[{'id':item.id,'name':item.name} for item in response.items]}
    if command is not None:
        answer['interpretation']={'source':command.engine,'selectedIntent':command.selected_intent or command.intent,
            'effectiveIntent':command.intent,'policy':command.policy_correction}
    if response.choices:
        answer['domainChoiceId']=str(uuid4())
        answer['domainChoices']=[{'id':c.item_id,'label':c.label} for c in response.choices]
        answer['_choiceRequest']=asdict(command) if command else None
    if response.confirmation:
        confirm=response.confirmation
        answer['_commercePlan']={'kind':'draft','domain':'shopping','token':confirm.token,
            'expiresAt':confirm.expires_at.timestamp(),'summary':confirm.summary}
    return answer


def commit_commerce_plan(db,uid,fid,cid,answer,request_id=None):
    plan=answer.pop('_commercePlan',None)
    if not plan: return answer
    if plan['kind']=='draft':
        action_id=str(uuid4())
        if plan['domain']=='budget':
            from modules.budget import agent
            with agent._lock: agent._pending.pop(plan['token'],None)
            plan['token']=action_id  # Durable common token; legacy memory token cannot execute twice.
        else:
            from modules.shopping.chat import chat
            with domain_transaction(db,uid,fid):
                pending=chat.svc.repo.get_pending(plan['token'],for_update=True)
                require(pending is not None,'확인할 요청을 찾지 못했어요.',409)
                pending.result['_commonContext']={'userId':str(uid),'fridgeId':str(fid),'conversationId':cid,'actionId':action_id}
                chat.svc.repo.add_pending(pending)
        answer['domainAction']={'id':action_id,'status':'pending','domain':plan['domain'],
            'token':plan['token'],'expiresAt':plan['expiresAt'],'userId':str(uid),'fridgeId':str(fid),
            'conversationId':cid,'proposal':plan.get('proposal'),'summary':plan.get('summary',[])}
        return answer
    if plan['kind']=='resolve':
        return resolve_action(db,uid,fid,cid,plan['actionId'],plan['choice'])
    require(plan['kind']=='shopping_command','요청 내용을 확인해 주세요.')
    key='unified-command:'+str(request_id or uuid4())
    previous=db.execute('SELECT * FROM operations WHERE user_id=%s AND key=%s',(uid,key)).fetchone()
    if previous:
        stored=json.loads(previous['response'])
        require(stored.get('fridgeId')==str(fid) and stored.get('conversationId')==cid,'다른 대화의 요청입니다.',409)
        require(previous['signature']==encode(plan),'다른 요청에 사용한 작업 번호입니다.',409)
        return stored['answer']
    from modules.shopping.chat import chat
    from modules.shopping.parser import ParsedCommand
    with domain_transaction(db,uid,fid):
        command=ParsedCommand(**plan['command'])
        response=chat._run(command,plan.get('itemId'),key,confirmed=command.engine=='rule')
    result=shopping_answer(response,command)
    result=commit_commerce_plan(db,uid,fid,cid,result,request_id)
    result['commerceChanged']=response.status=='done'
    result['engine']='single-agent'
    db.execute('INSERT INTO operations(user_id,key,signature,response) VALUES(%s,%s,%s,%s)',
        (uid,key,encode(plan),encode({'fridgeId':str(fid),'conversationId':cid,'answer':result})))
    return result


def resolve_choice(db,uid,fid,cid,choice_id,item_id):
    owned_conversation(db,uid,fid,cid)
    require(type(item_id) is int,'선택한 품목을 확인해 주세요.')
    previous=db.execute('SELECT * FROM operations WHERE user_id=%s AND key=%s',(uid,'unified-command:choice:'+choice_id)).fetchone()
    if previous:
        stored=json.loads(previous['response'])
        require(stored['fridgeId']==str(fid) and stored['conversationId']==cid,'다른 대화의 요청입니다.',409)
        require(json.loads(previous['signature']).get('itemId')==item_id,'이미 다른 품목을 선택한 요청입니다.',409)
        return stored['answer']
    for row in db.execute("SELECT id,content FROM messages WHERE user_id=%s AND fridge_id=%s AND conversation_id=%s AND role='assistant' ORDER BY id DESC",(uid,fid,cid)).fetchall():
        try: saved=json.loads(row['content'])
        except (TypeError,ValueError): continue
        if saved.get('domainChoiceId')!=choice_id: continue
        require(item_id in {item['id'] for item in saved.get('domainChoices',[])},'선택한 품목을 확인해 주세요.',409)
        require(isinstance(saved.get('_choiceRequest'),dict),'다시 요청해 주세요.',409)
        result=commit_commerce_plan(db,uid,fid,cid,{'_commercePlan':{'kind':'shopping_command','command':saved['_choiceRequest'],'itemId':item_id}},'choice:'+choice_id)
        saved['domainChoices']=[]
        db.execute('UPDATE messages SET content=%s WHERE id=%s AND user_id=%s AND fridge_id=%s AND conversation_id=%s',(encode(saved),row['id'],uid,fid,cid))
        return result
    require(False,'선택할 요청을 찾지 못했어요.',404)


def resolve_action(db,uid,fid,cid,action_id,choice):
    require(choice in ('confirm','cancel'),'확인 또는 취소를 선택해 주세요.')
    owned_conversation(db,uid,fid,cid)
    key='unified-action:'+action_id
    if getattr(db,'dialect',None)=='postgresql':
        db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(str(uid)+':'+key,))
    previous=db.execute('SELECT * FROM operations WHERE user_id=%s AND key=%s',(uid,key)).fetchone()
    if previous:
        stored=json.loads(previous['response'])
        require(stored['fridgeId']==str(fid) and stored['conversationId']==cid,'다른 대화의 요청입니다.',409)
        return stored['answer']
    rows=db.execute("SELECT id,content FROM messages WHERE user_id=%s AND fridge_id=%s AND conversation_id=%s AND role='assistant' ORDER BY id DESC",(uid,fid,cid)).fetchall()
    source=None
    for row in rows:
        try: saved=json.loads(row['content'])
        except (TypeError,ValueError): continue
        if saved.get('domainAction',{}).get('id')==action_id:
            source=(row,saved);break
    require(source is not None,'확인할 요청을 찾지 못했어요.',404)
    row,saved=source;action=saved['domainAction']
    require(action.get('userId')==str(uid) and action.get('fridgeId')==str(fid) and action.get('conversationId')==cid,'이 요청을 실행할 수 없어요.',403)
    require(action['status']=='pending','이미 종료된 요청이에요.',409)
    expired=action['expiresAt']<time.time()
    references=list(saved.get('commerceTargets',[]))
    if expired:
        text='확인 시간이 지났어요. 내용을 다시 말씀해 주세요.';status='expired'
    elif choice=='cancel':
        text='요청을 취소했어요. 반영하지 않았어요.';status='cancelled'
    else:
        with domain_transaction(db,uid,fid):
            if action['domain']=='budget':
                from modules.budget.agent import apply_proposal
                proposal=dict(action['proposal'])
                from datetime import date
                if isinstance(proposal.get('spent_on'),str): proposal['spent_on']=date.fromisoformat(proposal['spent_on'])
                result=apply_proposal(proposal,result_refs=references)
                text=result.message
                require(result.status=='completed',text,409)
            else:
                from modules.shopping.chat import chat
                context={'userId':str(uid),'fridgeId':str(fid),'conversationId':cid,'actionId':action_id}
                result=chat.confirm(action['token'],common_context=context);text=result.message
                if result.item: references=[{'id':result.item.id,'name':result.item.name}]
        status='completed'
    if (expired or choice=='cancel') and action['domain']=='shopping':
        from modules.shopping.chat import chat
        context={'userId':str(uid),'fridgeId':str(fid),'conversationId':cid,'actionId':action_id}
        with domain_transaction(db,uid,fid): chat.cancel(action['token'],common_context=context)
    action['status']=status
    db.execute('UPDATE messages SET content=%s WHERE id=%s AND user_id=%s AND fridge_id=%s AND conversation_id=%s',
        (encode(saved),row['id'],uid,fid,cid))
    result={'text':text,'matches':[],'engine':'single-agent','commerceDomain':action['domain'],
        'commerceChanged':status=='completed','domainAction':action,'commerceTargets':references}
    db.execute('INSERT INTO operations(user_id,key,signature,response) VALUES(%s,%s,%s,%s)',
        (uid,key,encode({'fridge':str(fid),'conversation':cid,'action':action_id}),
         encode({'fridgeId':str(fid),'conversationId':cid,'answer':result})))
    return result
