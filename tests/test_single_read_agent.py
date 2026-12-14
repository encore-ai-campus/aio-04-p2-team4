"""State/Node/Tool execution, Observation-driven choices and compatibility.

All model calls and services are simulated; no writes or paid API calls.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock,patch
from uuid import uuid4

from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from psycopg import OperationalError
import pytest

from modules.agent.state import AgentState,RequestContext,ToolName,Action,Limits,AgentFailure
from modules.agent.tools import ReadTool
from modules.agent.runner import run
from modules.agent.entrypoints import (read_intents,recipe_request,home_read_answer,inventory_request)


def state(*required,**kwargs):
    return AgentState(RequestContext('authenticated-user','selected-fridge','test'),
        '냉장고 목록과 식비를 알려줘',required,**kwargs)


def inventory():
    return [{'id':'stock-id','name':'달걀','ingredient_name':'달걀','amount':2,'unit':'개'}]


def recipes(**updates):
    return dict({'mode':'fridge','fridge_id':'selected-fridge','count':1,'primary_match_count':4,
        'recipes':[{'recipe_id':'recipe-id','title':'DB 레시피','owned_count':3,'total_count':4,
            'coverage_percent':75,'missing_ingredients':['양파']}],
        'recipeCards':[{'id':'recipe-id','name':'DB 레시피'}]},**updates)


def tool(name,callback=None,authorize=None):
    return ReadTool(name,callback or (lambda _:inventory()),authorize or (lambda:None))


def test_state_nodes_and_finish_are_explicit():
    s=state(ToolName.INVENTORY)
    chooser=Mock(return_value=('inventory_read',{}))
    run(s,[tool(ToolName.INVENTORY)],chooser=chooser)
    assert s.stop_reason=='completed' and s.tool_count==1
    assert [event['node'] for event in s.trace]==['prepare','decide','execute','observe','validate','decide','finish']
    assert s.observations[0].validated
    assert s.results[ToolName.INVENTORY]==inventory()
    chooser.assert_called_once()


def test_model_chooses_next_tool_from_observation_not_a_fixed_chain():
    s=state(ToolName.INVENTORY,ToolName.RECIPES)
    seen=[]
    def choose(system,history,text,definitions):
        import json
        context=json.loads(text);seen.append(context)
        if not context['observations']: return 'recipe_recommend',{}
        assert context['observations'][0]['tool']=='recipe_recommend'
        assert context['observations'][0]['summary']['count']==1
        return 'inventory_read',{}
    run(s,[tool(ToolName.INVENTORY),tool(ToolName.RECIPES,lambda _:recipes())],chooser=choose)
    assert [o.tool for o in s.observations]==[ToolName.RECIPES,ToolName.INVENTORY]
    assert len(seen)==2 and s.decision_engine=='llm'
    # The same runtime permits the reverse choice, not hard-coded recipe-first.
    other=state(ToolName.INVENTORY,ToolName.RECIPES)
    chooser=Mock(side_effect=[('inventory_read',{}),('recipe_recommend',{})])
    run(other,[tool(ToolName.INVENTORY),tool(ToolName.RECIPES,lambda _:recipes())],chooser=chooser)
    assert [o.tool for o in other.observations]==[ToolName.INVENTORY,ToolName.RECIPES]


def test_transient_retry_keeps_exact_arguments_and_records_observation():
    callback=Mock(side_effect=[OperationalError('sensitive connection details'),inventory()])
    s=state(ToolName.INVENTORY)
    run(s,[tool(ToolName.INVENTORY,callback)],fixed=Action('inventory_read',{'name':'달걀'}))
    assert s.attempts[ToolName.INVENTORY]==2
    assert [o.status for o in s.observations]==['error','ok']
    assert callback.call_args_list[0].args[0]==callback.call_args_list[1].args[0]
    assert 'sensitive' not in str(s.trace)


def test_retry_is_bounded_and_no_empty_result_on_error():
    s=state(ToolName.INVENTORY)
    callback=Mock(side_effect=OperationalError('private'))
    with pytest.raises(AgentFailure) as error:
        run(s,[tool(ToolName.INVENTORY,callback)],fixed=Action('inventory_read'))
    assert callback.call_count==2
    assert error.value.code=='DB_UNAVAILABLE'
    assert s.results=={} and s.error['status']==503


@pytest.mark.parametrize('action',[('delete_inventory',{}),('budget_read',{}),('inventory_read',{'user_id':'other-user'})])
def test_write_tools_other_tools_and_forged_identity_are_rejected(action):
    callback=Mock(return_value=inventory())
    with pytest.raises(AgentFailure):
        run(state(ToolName.INVENTORY),[tool(ToolName.INVENTORY,callback)],chooser=Mock(return_value=action))
    callback.assert_not_called()


def test_permission_rechecked_before_tool_and_not_retried():
    callback=Mock()
    guard=Mock(side_effect=HTTPException(403,'forbidden'))
    with pytest.raises(AgentFailure) as error:
        run(state(ToolName.INVENTORY),[tool(ToolName.INVENTORY,callback,guard)],fixed=Action('inventory_read'))
    assert error.value.status==403
    callback.assert_not_called();assert guard.call_count==1


def test_bad_tool_result_is_not_exposed_and_cannot_trigger_other_tool():
    s=state(ToolName.INVENTORY)
    with pytest.raises(AgentFailure) as error:
        run(s,[tool(ToolName.INVENTORY,lambda _:dict(sql='delete everything'))],fixed=Action('inventory_read'))
    assert error.value.code=='INVALID_OBSERVATION'
    assert s.results=={}


def test_recipe_policy_invalid_coverage_duplicate_and_limit_are_rejected():
    bad=recipes()
    bad['recipes'][0]['owned_count']=1
    for data in [bad,recipes(recipes=recipes()['recipes']*2,count=2),recipes(recipes=recipes()['recipes']*21,count=21)]:
        with pytest.raises(AgentFailure):
            run(state(ToolName.RECIPES),[tool(ToolName.RECIPES,lambda _:data)],fixed=Action('recipe_recommend'))


def test_empty_is_valid_and_unknown_recipe_inputs_stop_for_clarification():
    for data,reason in [(recipes(recipes=[],recipeCards=[],count=0),'completed'),
        (recipes(recipes=[],recipeCards=[],count=0,needs_clarification=True,message='재료명을 확인해 주세요.'),'needs_input')]:
        s=state(ToolName.RECIPES)
        run(s,[tool(ToolName.RECIPES,lambda _:data)],fixed=Action('recipe_recommend'))
        assert s.stop_reason==reason


def test_deadline_cancel_and_execution_limit():
    for options,code in [({'started':-1000},'AGENT_TIMEOUT'),({'cancelled':lambda:True},'AGENT_CANCELLED'),
                         ({'limits':Limits(max_tool_calls=0)},'TOOL_LIMIT')]:
        callback=Mock()
        with pytest.raises(AgentFailure) as error:
            run(state(ToolName.INVENTORY,**options),[tool(ToolName.INVENTORY,callback)],fixed=Action('inventory_read'))
        assert error.value.code==code
        callback.assert_not_called()


def test_cannot_finish_early_or_repeat_successful_tool():
    with pytest.raises(AgentFailure,match='종료'):
        run(state(ToolName.INVENTORY),[tool(ToolName.INVENTORY)],chooser=Mock(return_value=('finish_reading',{})))
    callback=Mock(return_value=inventory())
    with pytest.raises(AgentFailure) as error:
        run(state(ToolName.INVENTORY,ToolName.RECIPES),
            [tool(ToolName.INVENTORY,callback),tool(ToolName.RECIPES,lambda _:recipes())],
            chooser=Mock(side_effect=[('inventory_read',{}),('inventory_read',{})]))
    assert callback.call_count==1 and error.value.code=='INVALID_TOOL'


def test_state_is_isolated_between_concurrent_users():
    def request(uid):
        s=AgentState(RequestContext(uid,uid+'-fridge','test'),'보유 재료 조회',(ToolName.INVENTORY,))
        data=[dict(inventory()[0],name=uid)]
        return run(s,[tool(ToolName.INVENTORY,lambda _:data)],fixed=Action('inventory_read'))
    with ThreadPoolExecutor(max_workers=2) as executor:
        first,second=list(executor.map(request,['one','two']))
    assert first.run_id!=second.run_id
    assert first.results[ToolName.INVENTORY][0]['name']=='one'
    assert second.results[ToolName.INVENTORY][0]['name']=='two'
    assert all('one-fridge' not in str(event) for event in second.trace)


@pytest.mark.parametrize('query',['달걀 2개 등록해줘','예산 30만원으로 설정해줘','지출 삭제해줘','12000원 썼어 기록해줘','냉장고 재료 삭제하고 레시피 추천해줘'])
def test_write_requests_never_enter_the_agent(query):
    assert read_intents(query)==()


def test_read_gate_includes_compound_queries_and_recipe_exclusions():
    assert read_intents('냉장고에 뭐 있고 이번 달 식비 얼마 남았어?')==(ToolName.INVENTORY,ToolName.BUDGET)
    assert read_intents('새우 빼고 전복 레시피 추천해줘')==(ToolName.RECIPES,)
    assert read_intents('냉장고 재료로 뭐 만들어 먹을까?')==(ToolName.RECIPES,)
    assert read_intents('내 냉장고 재료로 레시피 알려줘')==(ToolName.RECIPES,)
    assert read_intents('식비 아끼는 레시피 알려줘')==(ToolName.RECIPES,)
    assert read_intents('냉장고 재료 알려줘')==(ToolName.INVENTORY,)
    assert read_intents('달걀 몇 개 남았어?')==(ToolName.INVENTORY,)


def test_recipe_adapter_preserves_data_without_extra_openai_or_sql():
    data=SimpleNamespace(fridge_id='selected-fridge',text='레시피 추천해줘')
    callback=Mock(return_value=recipes())
    with patch('shared.llm.choose_tool',side_effect=AssertionError('No extra LLM')):
        result=recipe_request(data,'user',callback)
    assert result==recipes()
    callback.assert_called_once_with(data,'user')


def test_native_inventory_adapter_returns_original_shape(monkeypatch):
    monkeypatch.setattr('modules.agent.entrypoints._scoped_auth',lambda _:None)
    assert inventory_request(inventory)==inventory()


def test_read_sse_skips_legacy_inventory_planner_and_general_ai():
    from modules.home.streaming import _run
    job=Mock();answer={'text':'재고 조회 결과','matches':[],'engine':'single-agent'}
    with (patch('modules.home.streaming.plan_inventory_chat',side_effect=AssertionError('No writes')),
          patch('modules.home.streaming.stream_reply',side_effect=AssertionError('No second model'))):
        _run(job,'냉장고 목록 보여줘',[],None,answer)
    job.emit.assert_called_once_with(answer['text']);job.finish.assert_called_once_with(answer)


def report():
    from modules.budget.reporting import SpendingReport
    return SpendingReport(period='month',start=date(2026,12,1),end=date(2026,12,31),
        previous_start=date(2026,11,1),previous_end=date(2026,11,30),spent=12000,
        previous_spent=10000,change=2000,budget=50000,remaining=38000,
        transaction_count=1,unpriced_count=0,by_day=[],by_store=[],by_source=[],by_member=[])


def budget_answer():
    from modules.budget.agent import AgentResponse
    return AgentResponse(status='answer',message='이번 달 식비 12,000원, 남은 예산 38,000원이에요.',
                         report=report().model_dump(mode='json'))


def test_home_compound_reads_are_scoped_and_composed_only_from_tool_data(monkeypatch):
    from shared.database import current_user_id,current_fridge
    uid,fid=str(uuid4()),str(uuid4());guard=Mock()
    handler=SimpleNamespace(uid=uid,fid=fid,db=Mock(),member=guard)
    def stock(args,message):
        assert str(current_user_id())==uid and str(current_fridge())==fid
        return inventory()
    def budget(args):
        assert str(current_user_id())==uid and str(current_fridge())==fid
        return budget_answer()
    monkeypatch.setattr('modules.agent.entrypoints._inventory_read',stock)
    monkeypatch.setattr('modules.agent.entrypoints._budget_read',budget)
    choose=Mock(side_effect=[('inventory_read',{}),('budget_read',{'period':'month'})])
    monkeypatch.setattr('shared.llm.choose_tool',choose)
    monkeypatch.setattr('shared.llm.enabled',lambda:True)
    result=home_read_answer(handler,'냉장고에 뭐 있고 이번 달 식비 얼마 남았어?')
    assert '달걀 2개' in result['text'] and '38,000원' in result['text']
    assert result['matches']==[] and result['engine']=='single-agent'
    assert choose.call_count==2 and guard.call_count==2
    assert current_user_id() is None and current_fridge() is None


def test_home_bridge_cancellation_stops_before_tool_or_legacy_write():
    from shared.home_activity.common import Problem
    handler=SimpleNamespace(uid=str(uuid4()),fid=str(uuid4()),db=Mock(),member=Mock(),agent_cancelled=lambda:True)
    with pytest.raises(Problem) as error:
        home_read_answer(handler,'냉장고 목록 보여줘')
    assert error.value.status==409
    handler.member.assert_not_called()


def test_budget_chat_api_uses_read_agent_and_leaves_write_route_unchanged(monkeypatch):
    from modules.budget import router as routes
    from shared.login_scope import login_scope
    from modules.budget.agent import AgentResponse
    app=FastAPI();app.include_router(routes.router);app.dependency_overrides[login_scope]=lambda:None
    monkeypatch.setattr('modules.agent.entrypoints._scoped_auth',lambda _:None)
    callback=Mock(return_value=budget_answer())
    monkeypatch.setattr('modules.agent.entrypoints._budget_read',callback)
    monkeypatch.setattr('shared.llm.enabled',lambda:True)
    monkeypatch.setattr('shared.llm.choose_tool',Mock(return_value=('budget_read',{'period':'month'})))
    legacy=Mock(return_value=AgentResponse(status='confirmation',message='기존 확인 초안',token='old-token'))
    monkeypatch.setattr(routes,'agent_handle',legacy)
    with TestClient(app) as client:
        response=client.post('/api/budget/agent/message',json={'text':'이번 달 식비 얼마 남았어?'})
        assert response.status_code==200
        data=response.json()
        assert set(data)==set(budget_answer().model_dump())
        assert data['report']['remaining']==38000 and data['engine']=='llm'
        legacy.assert_not_called();callback.assert_called_once()
        response=client.post('/api/budget/agent/message',json={'text':'예산 30만원으로 설정해줘'})
        assert response.status_code==200 and response.json()['token']=='old-token'
        legacy.assert_called_once()


def test_budget_report_api_keeps_exact_period_date_and_response(monkeypatch):
    from modules.budget import router as routes
    from shared.login_scope import login_scope
    app=FastAPI();app.include_router(routes.router);app.dependency_overrides[login_scope]=lambda:None
    monkeypatch.setattr('modules.agent.entrypoints._scoped_auth',lambda _:None)
    callback=Mock(return_value=report());monkeypatch.setattr(routes,'build_report',callback)
    with TestClient(app) as client,patch('shared.llm.choose_tool',side_effect=AssertionError('No new model call')):
        response=client.get('/api/budget/report?period=week&anchor=2026-12-09')
    assert response.status_code==200 and response.json()==report().model_dump(mode='json')
    callback.assert_called_once_with('week',date(2026,12,9))


def test_inventory_api_keeps_model_and_auth_errors(monkeypatch):
    from modules.fridge import router as routes
    from modules.fridge.schemas import FridgeItem
    from shared.login_scope import login_scope
    app=FastAPI();app.include_router(routes.api_router);app.dependency_overrides[login_scope]=lambda:None
    monkeypatch.setattr('modules.agent.entrypoints._scoped_auth',lambda _:None)
    item=FridgeItem(id=uuid4(),name='달걀',ingredient_name='달걀',amount=2,unit='개',storage_method='refrigerated')
    storage=Mock();storage.all.return_value=[item];monkeypatch.setattr(routes,'store',lambda:storage)
    with TestClient(app) as client:
        response=client.get('/api/fridge/items')
        assert response.status_code==200 and response.json()==[item.model_dump(mode='json')]
        def denied(_): raise HTTPException(403,'권한 없음')
        monkeypatch.setattr('modules.agent.entrypoints._scoped_auth',denied)
        assert client.get('/api/fridge/items').status_code==403
        assert storage.all.call_count==1


def test_observation_fridge_context_and_caller_limit_are_verified():
    for data,limits in [(recipes(fridge_id='another-fridge'),{}),(recipes(),{'recipe_limit':0})]:
        with pytest.raises(AgentFailure) as error:
            run(state(ToolName.RECIPES,constraints=limits),[tool(ToolName.RECIPES,lambda _:data)],fixed=Action('recipe_recommend'))
        assert error.value.code=='INVALID_OBSERVATION'
