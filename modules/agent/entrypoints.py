"""Compatibility adapters. Auth and existing business services remain owners."""
import re

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from .runner import run
from .state import Action,AgentFailure,AgentState,RequestContext,ToolName
from .tools import ReadTool


def existing_inventory_command(message):
    # Use the legacy write parser's vocabulary before admitting a read. A query
    # such as "수량 확인하고 1개 줄여줘" must reach that parser exactly once.
    from modules.home.inventory_dialogue import is_command
    return bool(is_command(message))


def read_intents(message):
    """A conservative admission gate, NOT a write-capable intent agent.

    Unsupported/write requests stay on their existing route. Once admitted,
    the common decision Node can select only the requested read capabilities.
    """
    from modules.recipes.integration import is_recipe_question
    compact=re.sub(r'\s+','',message)
    if existing_inventory_command(message): return ()
    if re.search(r'등록|추가|저장|수정|삭제|폐기|취소|환불|설정|변경|넣어|담아|구매완료|기록해|기록해줘',compact):
        return ()
    # "12,000원 썼어" is an existing write draft; "얼마 썼어?" is a read.
    if re.search(r'(?:원|만원).*(?:썼|결제|샀)',compact): return ()
    result=[]
    recipe=is_recipe_question(message)
    if recipe: result.append(ToolName.RECIPES)
    stock_query=bool(re.search(r'냉장고|보유재료|재고',compact) and re.search(r'뭐|무엇|몇|얼마|목록|보여|조회|알려|확인|남아|남았',compact))
    if not recipe and re.search(r'몇(?:개|봉|팩|모)|얼마나남',compact): stock_query=True
    if recipe and not re.search(r'목록|재고(?:조회|보여)|(?:뭐|무엇).*있|몇개.*남',compact): stock_query=False
    if stock_query:
        result.append(ToolName.INVENTORY)
    budget_query=bool(re.search(r'예산|식비|지출|가계부|쓴돈|썼|소비|금액',compact) and re.search(r'얼마|남았|남은|조회|보여|알려|합계|어디|많이|비교|리포트|내역',compact))
    if recipe and not re.search(r'(?:식비|예산|지출).*(?:얼마|남았|남은|합계|리포트|내역|조회)',compact): budget_query=False
    if budget_query:
        result.append(ToolName.BUDGET)
    return tuple(dict.fromkeys(result))


def _context(entrypoint):
    from shared.database import current_fridge,current_user_id
    uid,fid=current_user_id(),current_fridge()
    return RequestContext(str(uid) if uid else None,str(fid) if fid else None,entrypoint)


def _scoped_auth(context):
    from shared.database import enabled
    from shared.fridge_context import authorized_fridge
    if enabled():
        if not context.user_id or not context.fridge_id: raise HTTPException(401,'로그인이 필요해요.')
        authorized_fridge(context.user_id,context.fridge_id)


def inventory_request(callback):
    """GET /fridge/items retains its list[FridgeItem] response."""
    ctx=_context('inventory_api')
    state=AgentState(ctx,'냉장고 목록 조회',(ToolName.INVENTORY,))
    try:
        result=run(state,[ReadTool(ToolName.INVENTORY,lambda _:callback(),lambda:_scoped_auth(ctx))],
            fixed=Action(ToolName.INVENTORY.value),finalize=lambda s:s.results[ToolName.INVENTORY])
        return result.final_response
    except AgentFailure as error:
        raise HTTPException(error.status,error.message) from None


def recipe_request(data,user_id,callback):
    """No extra model calls or altered SQL for a dedicated recommendation API."""
    from modules.recipes.config import RecipeError
    ctx=RequestContext(user_id,str(data.fridge_id) if data.fridge_id else None,'recipe_api')
    def authorize():
        if not user_id: raise RecipeError('냉장고로 추천받으려면 먼저 로그인해 주세요.',401)
        # Existing callback resolves a sole fridge and checks membership itself.
    state=AgentState(ctx,data.text,(ToolName.RECIPES,),constraints={'recipe_limit':getattr(data,'limit',20)})
    try:
        return run(state,[ReadTool(ToolName.RECIPES,lambda _:callback(data,user_id),authorize)],
            fixed=Action(ToolName.RECIPES.value),finalize=lambda s:s.results[ToolName.RECIPES]).final_response
    except AgentFailure as error:
        raise RecipeError(error.message,error.status) from None


def budget_report_request(period,anchor,callback):
    """GET /budget/report retains SpendingReport and its supplied period/date."""
    ctx=_context('budget_report_api')
    state=AgentState(ctx,'가계부 리포트 조회',(ToolName.BUDGET,))
    def report(_):
        return {'status':'answer','message':'','engine':'rule','report':jsonable_encoder(callback(period,anchor))}
    try:
        return run(state,[ReadTool(ToolName.BUDGET,report,lambda:_scoped_auth(ctx))],
            fixed=Action(ToolName.BUDGET.value,{'period':period,'anchor':anchor}),
            finalize=lambda s:s.results[ToolName.BUDGET]['report']).final_response
    except AgentFailure as error:
        raise HTTPException(error.status,error.message) from None


def _budget_read(args):
    # Reuse formatting/calculation without calling the old domain intent agent.
    from modules.budget.llm_agent import _Args,_report
    return _report(_Args(period=args.period,day=args.anchor,focus=args.focus))


def budget_message_request(data):
    """None means a non-read request: keep the original draft/confirm flow."""
    if read_intents(data.text)!=(ToolName.BUDGET,): return None
    from modules.budget.agent import AgentResponse
    ctx=_context('budget_chat')
    state=AgentState(ctx,data.text,(ToolName.BUDGET,))
    try:
        output=run(state,[ReadTool(ToolName.BUDGET,_budget_read,lambda:_scoped_auth(ctx))],history=data.history)
        return AgentResponse.model_validate(dict(output.results[ToolName.BUDGET],engine=output.decision_engine))
    except AgentFailure as error:
        raise HTTPException(error.status,error.message) from None


def _inventory_read(args,message):
    from modules.fridge.store import store
    rows=store().all()
    if not args.name: return rows
    normalized=lambda value:re.sub(r'\s+','',value or '')
    if normalized(args.name) not in normalized(message):
        raise HTTPException(422,'조회할 재료명을 다시 확인해 주세요.')
    from modules.receipt.fridge_names import canonical_names
    canonical=canonical_names([args.name]).get(args.name.strip(),args.name)
    return [row for row in rows if normalized(row.ingredient_name or row.name)==normalized(canonical)
            or normalized(row.name)==normalized(args.name)]


def home_read_answer(handler,query,cid=None):
    """Home sync/SSE share one Agent; write/general chat is deliberately untouched."""
    requested=read_intents(query)
    from shared.database import scoped
    from shared.home_activity.common import Problem
    from modules.home.ai import conversation_history
    from shared.llm import Turn
    from .clarification import pending_recipe,lookup_correction
    pending=None
    # Existing writes and a clearly new query retain their original routes.
    correction=bool(re.search(r'그\s*재료|아까|말한|정정|뜻|이름.*(?:맞|수정)',query))
    if not requested:
        if existing_inventory_command(query): return None
        if re.search(r'등록|삭제|폐기|장보기|가계부|영수증|예산|지출|구매|저장|추가|넣어|기록|냉장고|소비기한|수량',query): return None
        if re.sub(r'[\s.!?]+','',query) in ('안녕','고마워','취소','그만','됐어','아니야'): return None
    if cid and (not requested or correction):
        rows=conversation_history(handler.db,handler.uid,handler.fid,cid,include_raw=True)
        pending=pending_recipe(rows,query)
    if pending:
        requested=(ToolName.INGREDIENTS,ToolName.RECIPES)
    if not requested: return None
    ctx=RequestContext(handler.uid,handler.fid,'home_chat',cid)
    state=AgentState(ctx,query,requested,pending_clarification=pending,
        cancelled=getattr(handler,'agent_cancelled',lambda:False))
    guard=lambda:handler.member(handler.fid)
    callbacks={ToolName.INVENTORY:lambda args:_inventory_read(args,query),
        ToolName.RECIPES:lambda _:handler.recommend_recipes(state.effective_message,include_metadata=True),
        ToolName.BUDGET:_budget_read,ToolName.INGREDIENTS:lambda args:lookup_correction(state,args)}
    # A known recipe request retains the existing zero-extra-call fast path.
    fixed=Action(ToolName.RECIPES.value) if requested==(ToolName.RECIPES,) else None
    history=[] if fixed or pending else [Turn(role=row['role'],text=row['content'][:500])
        for row in conversation_history(handler.db,handler.uid,handler.fid,cid)[-6:]]
    try:
        with scoped(handler.uid,handler.fid):
            return run(state,[ReadTool(name,callbacks[name],guard) for name in requested],
                fixed=fixed,history=history,finalize=_home_response).final_response
    except AgentFailure as error:
        raise Problem(error.status,error.message,error.code) from None


def _home_response(state):
    from modules.recipes.integration import recipe_answer
    text=[]; answer={'text':'','matches':[],'engine':'single-agent'}
    for name,data in state.results.items():
        if name==ToolName.RECIPES:
            result=recipe_answer(data);answer.update(result);text.append(result['text'])
        elif name==ToolName.INGREDIENTS:
            continue
        elif name==ToolName.INVENTORY:
            if not data: text.append('현재 조건에 맞는 보유 재료가 없어요.')
            else:
                lines=[f"· {row['name']} "+(f"{row['amount']:g}{row['unit']}" if row['amount']>0 else '(수량 확인 필요)') for row in data]
                text.append('현재 냉장고 보유 재료예요.\n'+'\n'.join(lines))
        else: text.append(data['message'])
    if state.clarification and state.pending_clarification:
        pending=state.pending_clarification
        answer.update(text=state.clarification,engine='recipe-ingredients',matches=[],recipeCards=[],
            needs_clarification=True,recommendation_mode='clarification',
            requested_inputs=list(pending.requested_inputs),requested_ingredients=[],
            unrecognized_inputs=list(pending.previous_unrecognized),notice=pending.notice)
    else:
        answer['text']='\n\n'.join(text)
    return answer
