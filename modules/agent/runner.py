"""Single bounded ReAct loop: decide -> execute -> observe -> validate -> decide."""
import logging

from .nodes import prepare_node,decide_node,execute_node,observe_node,validate_node,check_limits
from .state import AgentFailure,Phase
from .tools import registry

logger=logging.getLogger('aimeal.agent')
logger.setLevel(logging.INFO)
if not logger.hasHandlers():
    handler=logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(levelname)s aimeal.agent %(message)s'))
    logger.addHandler(handler)


def run(state,tools,*,chooser=None,fixed=None,history=(),finalize=None):
    available=registry(tools)
    try:
        prepare_node(state,available)
        while True:
            decide_node(state,available,chooser=chooser,fixed=fixed,history=history)
            if state.action.name=='finish_reading':
                if state.action.arguments:
                    raise AgentFailure('종료 인자에 데이터를 추가할 수 없어요.',502,'INVALID_ARGUMENTS')
                if state.pending and not state.clarification:
                    raise AgentFailure('필요한 조회를 마치기 전에 종료할 수 없어요.',502,'PREMATURE_FINISH')
                check_limits(state)
                state.phase=Phase.FINISH
                state.stop_reason='needs_input' if state.clarification else 'completed'
                state.final_response=finalize(state) if finalize else state.results
                state.record(status=state.stop_reason)
                return state
            observation=execute_node(state,available)
            observe_node(state,observation)
            validate_node(state,available)
    except AgentFailure as error:
        state.phase=Phase.FINISH
        state.stop_reason='error'
        state.error={'code':error.code,'status':error.status}
        state.record(status='error',reason=error.code)
        raise
    finally:
        # Only safe execution metadata; no personal records or private reasoning.
        for event in state.trace:
            logger.info('run=%s node=%s action=%s tool=%s status=%s valid=%s reason=%s attempt=%s summary=%s',
                state.run_id,event['node'],event.get('action'),event.get('tool'),
                event.get('status'),event.get('valid'),event.get('reason'),event.get('attempt'),event.get('summary'))
