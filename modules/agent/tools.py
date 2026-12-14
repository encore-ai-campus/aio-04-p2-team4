"""Tool allowlist: reads and domain planning; business writes run only at commit."""
from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Any, Callable, Literal

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

from .state import AgentFailure, ToolName


class NoArguments(BaseModel):
    model_config=ConfigDict(extra='forbid')


class InventoryArguments(NoArguments):
    name: str | None = Field(None,max_length=80)


class BudgetArguments(NoArguments):
    period: Literal['day','week','month'] | None = None
    anchor: date | None = None
    focus: Literal['total','store','forecast'] | None = None


ARGUMENT_TYPES={ToolName.INVENTORY:InventoryArguments,
                ToolName.RECIPES:NoArguments,ToolName.BUDGET:BudgetArguments,ToolName.COMMERCE:NoArguments}
DESCRIPTIONS={ToolName.INVENTORY:'현재 냉장고 보유 재료와 수량을 조회합니다. 저장하지 않습니다.',
    ToolName.COMMERCE:'기존 가계부·장보기 기능을 조회하거나 실행 전 계획을 준비합니다. 실제 변경은 별도 확인·저장 경로에서 처리합니다.',
    ToolName.RECIPES:'현재 요청 원문으로 기존 SQL 추천을 실행합니다. 조건·보유율·개수 정책을 바꿀 수 없습니다.',
    ToolName.BUDGET:'식비·예산·소비 리포트만 조회합니다. 지출·예산을 저장하거나 바꾸지 않습니다.'}


def validate_inventory(data):
    if not isinstance(data,list) or any(not isinstance(row,dict) or not {'id','name','amount','unit'}<=row.keys() for row in data):
        raise ValueError('inventory shape')
    if any(not isinstance(row['amount'],(int,float)) or isinstance(row['amount'],bool)
           or not isfinite(row['amount']) or row['amount']<0 for row in data):
        raise ValueError('inventory quantity')


def validate_recipes(data):
    # Membership, required-ID inclusion, exclusion rules, deduplication and exact
    # sorting remain enforced by the existing service and SQL, not by the LLM.
    if not isinstance(data,dict) or not isinstance(data.get('recipes'),list):
        raise ValueError('recipe shape')
    rows=data['recipes']
    if data.get('count',len(rows))!=len(rows): raise ValueError('recipe count')
    requested=data.get('recommendation_mode','').startswith('requested')
    cap=5 if data.get('ingredient_only_used') else 10 if requested else 20
    if len(rows)>cap: raise ValueError('recipe limit')
    ids=[str(row['recipe_id']) for row in rows]
    if len(ids)!=len(set(ids)): raise ValueError('duplicate recipes')
    if data.get('needs_clarification') and rows: raise ValueError('unresolved ingredients')
    primary=data.get('primary_match_count')
    for row in rows:
        if not row.get('title'): raise ValueError('recipe title')
        if data.get('ingredient_only_used'):
            if row.get('coverage_percent') is not None: raise ValueError('unapplied coverage')
            continue
        owned,total=row['owned_count'],row['total_count']
        if type(owned) is not int or type(total) is not int or not 0<=owned<=total or total==0:
            raise ValueError('recipe counts')
        if primary is not None:
            if primary>=4 and owned*4<total*3: raise ValueError('primary threshold')
            if primary<=3 and owned*5<total*2: raise ValueError('fallback threshold')
        if not isfinite(float(row['coverage_percent'])) or abs(float(row['coverage_percent'])-100*owned/total)>.011:
            raise ValueError('coverage display')
        if not isinstance(row['missing_ingredients'],list): raise ValueError('missing shape')
    if 'recipeCards' in data:
        if [str(row['id']) for row in data['recipeCards']]!=ids: raise ValueError('untrusted cards')


def validate_budget(data):
    from modules.budget.agent import AgentResponse
    from modules.budget.reporting import SpendingReport
    parsed=AgentResponse.model_validate(data)
    if parsed.status!='answer' or parsed.token or parsed.proposal or parsed.report is None:
        raise ValueError('budget must be read only')
    SpendingReport.model_validate(parsed.report)


# Lazy wrappers avoid importing a second agent or any additional SQL implementation.
def _validate_lookup(data):
    from .clarification import validate_lookup
    validate_lookup(data)


VALIDATORS={ToolName.INVENTORY:validate_inventory,ToolName.RECIPES:validate_recipes,ToolName.BUDGET:validate_budget}
VALIDATORS[ToolName.INGREDIENTS]=_validate_lookup

def validate_commerce(data):
    if not isinstance(data,dict) or not isinstance(data.get('text'),str) or data.get('commerceDomain') not in ('shopping','budget'):
        raise ValueError('commerce result')

VALIDATORS[ToolName.COMMERCE]=validate_commerce


@dataclass(frozen=True)
class ReadTool:
    name: ToolName
    execute: Callable[[BaseModel], Any]
    authorize: Callable[[], None]

    @property
    def argument_type(self):
        if self.name==ToolName.INGREDIENTS:
            from .clarification import IngredientArguments
            return IngredientArguments
        return ARGUMENT_TYPES[self.name]

    @property
    def retry_budget_seconds(self):
        return 80 if self.name==ToolName.RECIPES else 20

    def definition(self):
        schema=self.argument_type.model_json_schema()
        return {'type':'function','function':{'name':self.name.value,
            'description':DESCRIPTIONS.get(self.name,'조회용 표준 재료 사전·동의어를 확인합니다.'),'parameters':schema}}

    def invoke(self, arguments):
        # No arbitrary SQL, function import, user_id or fridge_id in arguments.
        args=self.argument_type.model_validate(arguments)
        self.authorize()
        return jsonable_encoder(self.execute(args))

    def validate(self,data):
        VALIDATORS[self.name](data)


class PlanningTool(ReadTool):
    """Same validated interface, without allowing automatic business-write retries."""


def registry(tools):
    result={tool.name:tool for tool in tools}
    if len(result)!=len(tools) or any(name not in VALIDATORS for name in result):
        raise AgentFailure('허용되지 않은 조회 도구입니다.',502,'INVALID_TOOL')
    return result
