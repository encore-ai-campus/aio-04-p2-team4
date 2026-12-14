"""Explicit intent checks and wrong-choice correction without model/DB calls."""
import pytest
from shared.chat_intent_policy import explicit_shopping_add,current_balance_requested,forecast_requested
from modules.shopping import parser


@pytest.mark.parametrize('text',[
    '장보기 목록에 마요네즈 한 병 추가해줘',
    '장보기 목록에 마요네즈 1병 추가해 주세요!',
])
def test_explicit_add_beats_list_word(text,monkeypatch):
    monkeypatch.setattr(parser,'_find_site',lambda value:(None,False,value))
    result=parser.parse_command(text)
    assert (result.intent,result.item,result.quantity,result.unit)==('add','마요네즈',1,'병')


@pytest.mark.parametrize('text',[
    '추가한 장보기 목록 보여줘',
    '장보기 목록에 마요네즈 추가하지 마',
    '마요네즈가 없으면 추가해줘',
    '장보기 추가 방법을 알려줘',
])
def test_not_an_unconditional_add(text):
    assert not explicit_shopping_add(text)


@pytest.mark.parametrize('text',[
    '이번 달 식비 얼마나 남았어?', '얼마 남았어?', '현재 잔액 알려줘',
    '예측 말고 현재 잔액 알려줘',
])
def test_current_balance_not_forecast(text):
    assert current_balance_requested(text)
    assert not forecast_requested(text)


@pytest.mark.parametrize('text',[
    '이대로 식비를 쓰면 월말에 얼마 남을까?', '이번 달 예산 넘을까?',
])
def test_explicit_forecast_is_preserved(text):
    assert forecast_requested(text)
    assert not current_balance_requested(text)


def test_agent_budget_tool_rejects_unrequested_forecast():
    from modules.agent.state import AgentState,RequestContext,ToolName,Action
    from modules.agent.tools import ReadTool
    from modules.agent.nodes import execute_node
    state=AgentState(RequestContext('user','fridge','test'),'이번 달 식비 얼마나 남았어?',(ToolName.BUDGET,))
    state.action=Action(ToolName.BUDGET.value,{'focus':'forecast'})
    received=[]
    tool=ReadTool(ToolName.BUDGET,lambda args:received.append(args) or {},lambda:None)
    observation=execute_node(state,{ToolName.BUDGET:tool})
    assert observation.status=='ok'
    assert received[0].focus=='total'
