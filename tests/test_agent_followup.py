"""Controlled follow-up/ReAct/SSE demos. No live model calls or DB writes."""
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4
from queue import Queue
from threading import Event
import json
import time

import pytest
from psycopg import OperationalError

from modules.agent import entrypoints
from modules.agent.state import AgentState,RequestContext,ToolName,Action,AgentFailure
from modules.agent.runner import run
from modules.agent.tools import ReadTool


ORIGINAL='전복과 ABC채소로 레시피 추천해줘. 새우는 제외해줘.'


def question(names=None):
    return {'text':'재료 사전에서 찾지 못한 재료: ABC채소. 사용할 재료명을 확인해 다시 입력해 주세요.',
        'engine':'recipe-ingredients','matches':[],'recipeCards':[],
        'needs_clarification':True,'recommendation_mode':'clarification',
        'requested_inputs':names or ['전복','ABC채소'],'requested_ingredients':['전복'],
        'unrecognized_inputs':['ABC채소'],'notice':'기본 양념 제외 기준'}


def recipe_result(clarify=False,names=None):
    if clarify:
        return {'recipes':[],'count':0,'recipeCards':[], 'primary_match_count':0,
            'needs_clarification':True,'recommendation_mode':'clarification',
            'requested_inputs':names or ['전복','ABC채소'],'requested_ingredients':['전복'],
            'unrecognized_requested_inputs':['ABC채소'],'unrecognized_inputs':['ABC채소'],
            'message':question()['text'],'notice':'기본 양념 제외 기준'}
    row={'recipe_id':'existing-recipe','title':'DB에 있는 전복 청경채 요리','owned_count':3,'total_count':4,
        'coverage_percent':75,'missing_ingredients':['양파'],'unrecognized_inputs':[]}
    return {'recipes':[row],'recipeCards':[dict(row,id=row['recipe_id'],name=row['title'])],
        'count':1,'primary_match_count':4,'requested_ingredients':['전복','청경채'],
        'requested_ingredient_ids':['existing-id-1','existing-id-2'],
        'requested_inputs':['전복','청경채'],'ingredients':['달걀'],
        'recommendation_mode':'requested_coverage','needs_clarification':False,
        'message':'요청한 재료를 포함한 기존 추천 결과입니다.','notice':'기본 양념 제외 기준'}


@pytest.fixture
def environment(monkeypatch):
    rows=[];calls=[];states=[];guards=[]
    def history(db,uid,fid,cid,include_raw=False):
        assert include_raw
        return rows
    monkeypatch.setattr('modules.home.ai.conversation_history',history)
    monkeypatch.setattr('shared.llm.enabled',lambda:True)
    monkeypatch.setattr('shared.llm.choose_tool',Mock(side_effect=AssertionError('No duplicate chooser needed')))
    monkeypatch.setattr('shared.llm.ask_json',Mock(return_value={'replacements':[{'original':'ABC채소','replacement':'청경채'}]}))
    monkeypatch.setattr('modules.receipt.fridge_names.canonical_names',
        lambda names:{n:n for n in names if n in ('전복','청경채','새우','달걀')})
    def execute(state,*args,**kwargs):
        result=run(state,*args,**kwargs);states.append(result);return result
    monkeypatch.setattr(entrypoints,'run',execute)
    def recommend(query='',include_metadata=False):
        calls.append(query)
        return recipe_result(clarify='ABC채소' in query)
    handler=SimpleNamespace(uid=str(uuid4()),fid=str(uuid4()),db=Mock(),
        member=lambda fid:guards.append(fid),recommend_recipes=recommend)
    return SimpleNamespace(rows=rows,calls=calls,states=states,handler=handler,guards=guards)


def add_history(env,answer,source=ORIGINAL):
    env.rows[:]=[{'role':'assistant','content':json.dumps(answer,ensure_ascii=False)},
                 {'role':'user','content':source}]


def trace(state):
    return [{k:v for k,v in row.items() if k in ('node','action','tool','status','valid','reason','summary','attempt')}
            for row in state.trace]


def test_demo_normal_request_uses_one_existing_recommendation(environment):
    env=environment
    answer=entrypoints.home_read_answer(env.handler,'전복과 청경채 레시피 추천해줘',1)
    assert answer['matches']==['existing-recipe']
    assert len(env.calls)==1
    state=env.states[0]
    assert state.required_ingredient_ids==('existing-id-1','existing-id-2')
    assert state.actual_inventory_names==('달걀',)
    assert state.stop_reason=='completed' and state.observations[0].validated
    print('TRACE_NORMAL='+json.dumps(trace(state),ensure_ascii=False))


def test_demo_question_then_reply_preserves_and_and_exclusions(environment):
    env=environment
    first=entrypoints.home_read_answer(env.handler,ORIGINAL,1)
    assert first['needs_clarification'] and first['recipeCards']==[]
    add_history(env,first)
    second=entrypoints.home_read_answer(env.handler,'청경채',1)
    assert second['matches']==['existing-recipe']
    assert env.calls==[ORIGINAL,ORIGINAL.replace('ABC채소','청경채')]
    assert '전복' in env.calls[-1] and '새우는 제외해줘' in env.calls[-1]
    assert [o.tool for o in env.states[-1].observations]==[ToolName.INGREDIENTS,ToolName.RECIPES]
    assert env.states[0].stop_reason=='needs_input'
    assert env.states[-1].stop_reason=='completed'
    assert not ({'pending_clarification','effective_query','state','observations'} & set(second))
    print('TRACE_QUESTION='+json.dumps(trace(env.states[0]),ensure_ascii=False))
    print('TRACE_REPLY='+json.dumps(trace(env.states[-1]),ensure_ascii=False))


def test_streaming_generating_message_does_not_hide_previous_question(environment):
    env=environment;add_history(env,question())
    env.rows[:0]=[{'role':'assistant','content':json.dumps({'status':'generating'})},
                  {'role':'user','content':'청경채'}]
    assert entrypoints.home_read_answer(env.handler,'청경채',1)['matches']==['existing-recipe']


@pytest.mark.parametrize('replacements',[
    [{'original':'전복','replacement':'청경채'}],
    [{'original':'ABC채소','replacement':'모르는채소'}],
    [],
])
def test_cannot_drop_known_required_material_or_guess_unrecognized(environment,monkeypatch,replacements):
    env=environment;add_history(env,question())
    monkeypatch.setattr('shared.llm.ask_json',Mock(return_value={'replacements':replacements}))
    message='청경채 모르는채소'
    answer=entrypoints.home_read_answer(env.handler,message,1)
    assert answer['needs_clarification'] and answer['matches']==[]
    assert env.calls==[]
    assert answer['requested_inputs']==['전복','ABC채소']


def test_multiple_unknowns_require_all_corrections(environment,monkeypatch):
    env=environment
    source='전복과 ABC채소와 XYZ채소로 레시피 추천해줘. 새우 제외.'
    initial=question(['전복','ABC채소','XYZ채소'])
    add_history(env,initial,source)
    answer=entrypoints.home_read_answer(env.handler,'청경채',1)
    assert answer['needs_clarification'] and env.calls==[]
    monkeypatch.setattr('shared.llm.ask_json',Mock(return_value={'replacements':[
        {'original':'ABC채소','replacement':'청경채'},{'original':'XYZ채소','replacement':'달걀'}]}))
    add_history(env,answer,source)
    answer=entrypoints.home_read_answer(env.handler,'ABC채소는 청경채, XYZ채소는 달걀',1)
    assert answer['matches']==['existing-recipe']
    assert env.calls==[source.replace('ABC채소','청경채').replace('XYZ채소','달걀')]


def test_hallucinated_replacement_not_in_user_reply_is_rejected(environment,monkeypatch):
    env=environment;add_history(env,question())
    monkeypatch.setattr('shared.llm.ask_json',Mock(return_value={'replacements':[
        {'original':'ABC채소','replacement':'양파'}]}))
    from shared.home_activity.common import Problem
    with pytest.raises(Problem) as error:
        entrypoints.home_read_answer(env.handler,'청경채',1)
    assert error.value.status==422 and env.calls==[]


def test_unavailable_original_context_asks_full_request_without_guessing(environment):
    env=environment
    env.rows[:]=[{'role':'assistant','content':json.dumps(question())}]
    answer=entrypoints.home_read_answer(env.handler,'청경채',1)
    assert answer['needs_clarification'] and '전체 조건' in answer['text']
    assert env.calls==[]


@pytest.mark.parametrize('message',['냉장고에 달걀 2개 등록해줘','장보기 목록에 두부 추가해줘','예산 30만원 설정해줘'])
def test_pending_recipe_does_not_hijack_existing_write_routes(environment,message):
    env=environment;add_history(env,question())
    assert entrypoints.home_read_answer(env.handler,message,1) is None
    assert env.calls==[]


def test_general_unrecognized_stock_is_not_a_new_mandatory_question(environment):
    env=environment
    env.handler.recommend_recipes=Mock(return_value=dict(recipe_result(),unrecognized_inputs=['냉장고미인식명']))
    answer=entrypoints.home_read_answer(env.handler,'냉장고 재료로 레시피 추천해줘',1)
    assert not answer.get('needs_clarification')
    assert answer['unrecognized_inputs']==['냉장고미인식명']


def test_demo_transient_read_retries_once_and_never_changes_arguments():
    s=AgentState(RequestContext('user','fridge','test'),'냉장고 조회',(ToolName.INVENTORY,))
    result=[{'id':'stock','name':'달걀','amount':1,'unit':'개'}]
    read=Mock(side_effect=[OperationalError('simulated temporary outage'),result])
    run(s,[ReadTool(ToolName.INVENTORY,read,lambda:None)],fixed=Action('inventory_read',{'name':'달걀'}))
    assert read.call_count==2 and read.call_args_list[0]==read.call_args_list[1]
    assert s.stop_reason=='completed'
    assert [o.status for o in s.observations]==['error','ok']
    print('TRACE_RETRY='+json.dumps(trace(s),ensure_ascii=False))


def test_not_enough_time_does_not_start_retry():
    s=AgentState(RequestContext('user','fridge','test'),'냉장고 조회',(ToolName.INVENTORY,))
    def failure(args):
        s.started=time.monotonic()-75
        raise OperationalError('controlled outage')
    callback=Mock(side_effect=failure)
    with pytest.raises(AgentFailure) as error:
        run(s,[ReadTool(ToolName.INVENTORY,callback,lambda:None)],fixed=Action('inventory_read'))
    assert error.value.code=='RETRY_TIME_BUDGET' and callback.call_count==1


def test_recipe_service_api_error_is_not_wrapped_in_another_full_retry():
    from modules.recipes.config import RecipeError
    s=AgentState(RequestContext('user','fridge','test'),'추천',(ToolName.RECIPES,))
    callback=Mock(side_effect=RecipeError('OpenAI 일시 오류',429))
    with pytest.raises(AgentFailure):
        run(s,[ReadTool(ToolName.RECIPES,callback,lambda:None)],fixed=Action('recipe_recommend'))
    assert callback.call_count==1


def test_sse_sends_meta_before_read_agent_and_preserves_event_names(monkeypatch):
    from modules.home import streaming
    output=[];seen=[]
    class FakeJob:
        def __init__(self,handler,db_factory,request_id,query,cid,engine=None):
            self.uid=handler.uid;self.fid=handler.fid;self.request_id=request_id
            self.meta={'requestId':request_id,'conversationId':cid,'engine':engine}
            self.result=None;self.finished_at=None;self.cancelled=Event();self.events=Queue();self.started=time.monotonic()
        def emit(self,text): self.events.put(('delta',{'text':text}))
        def finish(self,answer=None,**kwargs):
            self.result=answer;self.finished_at=time.monotonic();self.events.put(('done',answer))
        def stop(self,**kwargs): self.finish({'text':'중지','engine':'single-agent','status':'stopped'})
    class ImmediateThread:
        def __init__(self,target,args,daemon=True): self.target=target;self.args=args
        def start(self): self.target(*self.args)
    def reader(job,query):
        assert any(b'event: meta' in part for part in output)
        seen.append('read_agent')
        return {'text':'검증된 조회 결과','matches':[],'engine':'single-agent'}
    handler=SimpleNamespace(uid='user',fid='fridge',body={'requestId':str(uuid4())},
        db=Mock(),prepare_chat=lambda:('냉장고 목록 보여줘',1,{'text':'기본','engine':'local'}),
        send_response=Mock(),send_header=Mock(),end_headers=Mock(),
        wfile=SimpleNamespace(write=output.append,flush=lambda:None))
    handler.db.execute.return_value.fetchone.return_value=None
    monkeypatch.setattr(streaming,'ChatJob',FakeJob)
    monkeypatch.setattr(streaming,'_read_from_job',reader)
    monkeypatch.setattr(streaming.threading,'Thread',ImmediateThread)
    monkeypatch.setattr(streaming,'plan_inventory_chat',Mock(side_effect=AssertionError('read must not enter writes')))
    monkeypatch.setattr(streaming,'_jobs',{})
    streaming.start_chat_stream(handler,Mock())
    assert seen==['read_agent']
    events=b''.join(output)
    assert b'event: meta' in events and b'event: delta' in events and b'event: done' in events


def test_stop_after_read_admission_does_not_call_later_planner_or_tools(monkeypatch):
    from modules.home import streaming
    job=Mock();job.cancelled=Event();job.result=None
    def reader(job,query):
        job.cancelled.set();return None
    job.read_agent=reader
    planner=Mock(side_effect=AssertionError('no work after cancellation'))
    monkeypatch.setattr(streaming,'plan_inventory_chat',planner)
    streaming._run(job,'냉장고 조회',[],None,{'engine':'local','text':'기본'})
    planner.assert_not_called();job.stop.assert_called_once()
