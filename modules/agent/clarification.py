"""Read-only recipe clarification using existing conversation metadata and lookup.

No new DB fields/tables, no rewritten SQL, no global pending-user registry.
Only explicitly corrected unresolved names can change; other AND conditions and
the original message (including exclusions) remain intact.
"""
import json
import re
from typing import TypedDict
from pydantic import Field

from .state import RecipeClarification,AgentFailure,ToolName,Action,AgentState
from .tools import NoArguments


class Replacement(NoArguments):
    original: str = Field(min_length=1,max_length=80)
    replacement: str = Field(min_length=1,max_length=80)


class IngredientArguments(NoArguments):
    replacements: list[Replacement] = Field(max_length=30)


class IngredientLookupResult(TypedDict):
    canonical_names: dict[str,str]
    needs_clarification: bool
    requested_inputs: list[str]
    unresolved_inputs: list[str]
    effective_query: str | None
    message: str


def compact(value):
    return re.sub(r'\s+','',value)


def _decoded(row):
    try:
        value=json.loads(row['content'])
        return value if isinstance(value,dict) else {}
    except (TypeError,ValueError):
        return {}


def pending_recipe(rows,current_message):
    from modules.recipes.integration import is_recipe_question
    usable=[row for row in rows if row['role'] in ('user','assistant')
            and not (row['role']=='assistant' and _decoded(row).get('status')=='generating')]
    # Streaming inserts the current user and generating reply before the worker.
    if usable and usable[0]['role']=='user' and usable[0]['content']==current_message:
        usable=usable[1:]
    if not usable or usable[0]['role']!='assistant': return None
    answer=_decoded(usable[0])
    if not answer.get('needs_clarification') or answer.get('recommendation_mode')!='clarification': return None
    names=answer.get('requested_inputs')
    if not isinstance(names,list) or not names or any(not isinstance(n,str) or not n for n in names): return None
    source=next((row['content'] for row in usable[1:] if row['role']=='user'
        and is_recipe_question(row['content'])
        and all(compact(name) in compact(row['content']) for name in names)),None)
    return RecipeClarification(source,tuple(names),answer.get('text',''),
        tuple(answer.get('unrecognized_inputs',[])),answer.get('notice',''))


def correction_action(state):
    from shared import llm
    pending=state.pending_clarification
    if pending.source_message is None:
        state.clarification='이전 요청의 전체 조건을 확인할 수 없어요. 사용할 재료와 제외 조건을 함께 적어 다시 요청해 주세요.'
        state.missing_fields=('original_recipe_request',)
        return Action('finish_reading',reason='original_context_unavailable')
    if state.remaining_seconds<12:
        raise AgentFailure('재료명 확인을 시작할 시간이 부족해요. 다시 요청해 주세요.',504,'AGENT_TIMEOUT')
    if llm.enabled():
        state.decision_engine='llm'
        system='''이전 레시피 요청의 재료명 확인 질문에 대한 현재 답변만 추출하세요.
이전 질문에서 확인을 요구한 재료명의 교정만 replacements에 넣으세요.
original은 기존 requested_inputs에 있는 원문 이름, replacement는 현재 답변에 실제 있는 원문 이름입니다.
이전 정상 재료를 제거하거나 동의어·재료 ID를 추측하지 마세요. 다른 업무 요청이나 단순 동의이면 replacements=[]입니다.
확인 대상이 하나이고 답변이 재료명 하나이면 그 대상을 교정합니다. 여러 대상이면 명시된 연결만 추출하세요.'''
        try:
            value=llm.ask_json(system,json.dumps({'requested_inputs':pending.requested_inputs,
                'question':pending.question,'answer':state.message},ensure_ascii=False),
                IngredientArguments.model_json_schema())
        except llm.LLMUnavailable:
            raise AgentFailure('재료명 확인 응답을 읽지 못했어요. 다시 시도해 주세요.',503,'CLARIFICATION_UNAVAILABLE') from None
    else:
        targets=[name for name in pending.requested_inputs if name in pending.question]
        value={'replacements':[{'original':targets[0],'replacement':state.message.strip()}]} if len(targets)==1 else {'replacements':[]}
    try:
        args=IngredientArguments.model_validate(value)
    except ValueError:
        raise AgentFailure('재료명 확인 결과 형식이 올바르지 않아요.',502,'INVALID_ARGUMENTS') from None
    if any(item.original not in pending.requested_inputs or compact(item.replacement) not in compact(state.message)
           for item in args.replacements):
        raise AgentFailure('말씀하신 재료명을 정확히 확인하지 못했어요. 재료명을 다시 알려 주세요.',422,'UNSUPPORTED_CORRECTION')
    return Action(ToolName.INGREDIENTS.value,args.model_dump(),'explicit_recipe_name_correction')


def lookup_correction(state: 'AgentState',args: IngredientArguments) -> IngredientLookupResult:
    from modules.receipt.fridge_names import canonical_names
    pending=state.pending_clarification
    # This extra lookup is only for a clarification reply. Normal recommendation
    # still performs its mapping exactly once inside the existing service.
    names=list(pending.requested_inputs)+[item.replacement for item in args.replacements]
    canonical=canonical_names(names)
    unresolved=[name for name in pending.requested_inputs if name not in canonical]
    replacements={item.original:item.replacement for item in args.replacements}
    valid=(len(replacements)==len(args.replacements) and set(replacements)==set(unresolved)
           and bool(unresolved) and all(value in canonical for value in replacements.values()))
    query=pending.source_message
    if valid:
        for old,new in replacements.items(): query=query.replace(old,new)
        valid=all(query.count(name)>=pending.source_message.count(name)
                  for name in pending.requested_inputs if name not in unresolved)
        valid=valid and all(old not in query for old in unresolved)
        valid=valid and all(compact(new) in compact(query) for new in replacements.values())
    return {'canonical_names':canonical,'needs_clarification':not valid,
        'requested_inputs':list(pending.requested_inputs),'unresolved_inputs':unresolved,
        'effective_query':query if valid else None,
        'message':('확인이 필요한 재료('+', '.join(unresolved or pending.requested_inputs)+')의 이름을 정확히 알려 주세요. '
                   '기존에 확인된 다른 재료와 제외 조건은 그대로 유지합니다.') if not valid else ''}


def validate_lookup(data):
    if not isinstance(data,dict) or not isinstance(data.get('canonical_names'),dict): raise ValueError('lookup shape')
    if type(data.get('needs_clarification')) is not bool: raise ValueError('lookup status')
    if data['needs_clarification']:
        if not isinstance(data.get('message'),str) or not data['message']: raise ValueError('lookup question')
    elif not isinstance(data.get('effective_query'),str) or not data['effective_query']:
        raise ValueError('missing corrected query')
