"""장보기 문장 해석 (LLM).

parser.py와 같은 ParsedCommand를 돌려줍니다. 저장·변경은 하지 않습니다.
LLM을 쓸 수 없거나 답이 이상하면 LLMUnavailable을 내고, chat.py가 규칙 기반 해석을 씁니다.
"""
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from dataclasses import replace
import logging
from shared.chat_intent_policy import explicit_shopping_add

from modules.budget.agent import spoken_amount
from shared.llm import LLMUnavailable, Turn, choose_tool, tool

from .parser import PERIODS, UNITS, ParsedCommand, find_quantity, normalize_text, parse_command

# 기능 이름 → chat.py의 의도
INTENTS = {
    "add_item": "add",
    "record_cart": "cart",
    "record_purchase": "purchase",
    "change_quantity": "update",
    "remove_item": "delete",
    "hold_item": "hold",
    "unhold_item": "unhold",
    "list_to_buy": "query",
    "purchase_history": "history",
    "cancel_purchase": "purchase_cancel",
    "cannot_handle": "unknown",
}

SYSTEM = """너는 장보기 앱의 문장 해석기다. 사용자의 마지막 말에 맞는 기능 하나를 고른다.
- 말하지 않은 값은 반드시 null. 수량·금액을 짐작하지 않는다. '떨어졌어'만으로는 수량을 알 수 없다.
- 앞에서 되물은 질문에 답한 것이면 앞 대화의 값과 합쳐 하나로 만든다. 이미 처리한 요청은 다시 하지 않는다.
- item은 품목 이름만, 사용자가 쓴 말 그대로. 가게·쇼핑몰 이름(쿠팡·컬리 등)·수량·조사는 뺀다.
- '살 거야/사야 해/떨어졌어'는 add_item, '담았어'는 record_cart, 이미 '샀어/결제했어'는 record_purchase, 산 것을 묻는 말은 purchase_history.
- '목록에 품목을 추가해줘'는 목록 조회가 아니라 add_item이다. 목록이라는 단어보다 사용자가 요청한 동작을 우선한다.
- amount는 실제로 낸 총액(원). '삼만 오천 원'은 35000.
- 안 샀다, 살까 말까처럼 하지 않은 일은 기록하지 않는다.
- 품목이 둘 이상인 기록 요청은 cannot_handle(several), 장보기와 상관없으면 unsupported, 뜻이 불분명하면 unclear."""


class _Args(BaseModel):
    model_config = ConfigDict(extra="ignore")

    item: str | None = Field(None, max_length=50)
    quantity: float | None = Field(None, ge=0, le=9999, allow_inf_nan=False)
    unit: str | None = Field(None, max_length=10)
    amount: int | None = Field(None, ge=0, le=100_000_000)
    more: bool | None = None
    target: str | None = None
    period: str | None = None
    reason: str | None = None


def _tools() -> list[dict]:
    item = {"item": {"type": ["string", "null"]}}
    count = {"quantity": {"type": ["number", "null"]}, "unit": {"type": ["string", "null"], "description": "모, 팩, 개 등"}}
    return [
        tool("add_item", "살 것 목록에 추가", {**item, **count}),
        tool("record_cart", "쇼핑몰 장바구니에 담았다고 기록", {**item, **count, "more": {"type": ["boolean", "null"], "description": "'더 담았어'면 true"}}),
        tool("record_purchase", "이미 산 것을 기록", {**item, **count, "amount": {"type": ["integer", "null"]}}),
        tool("change_quantity", "목록에 있는 품목의 수량을 바꿈", {**item, **count, "target": {"type": ["string", "null"], "enum": ["planned", "cart", None], "description": "장바구니 수량이면 cart"}}),
        tool("remove_item", "살 것 목록에서 삭제", {**item}),
        tool("hold_item", "나중에 사려고 보류. 보류한 것을 물을 때도 item을 null로", {**item}),
        tool("unhold_item", "보류한 품목을 다시 살 것에 넣음", {**item}),
        tool("list_to_buy", "아직 사야 할 것 조회", {**item}),
        tool("purchase_history", "산 기록 조회", {**item, "period": {"type": ["string", "null"], "enum": [*(name for name, _ in PERIODS), None]}}),
        tool("cancel_purchase", "구매 기록을 취소해 달라는 요청"),
        tool("cannot_handle", "맞는 기능이 없음", {"reason": {"type": "string", "enum": ["several", "unsupported", "unclear"]}}),
    ]


def interpret(text: str, history: list[Turn]) -> ParsedCommand:
    name, raw_args = choose_tool(SYSTEM, history, text, _tools())
    try:
        args = _Args.model_validate(raw_args)
    except ValidationError as error:
        raise LLMUnavailable("bad arguments") from error
    if explicit_shopping_add(text) and INTENTS[name]!='add' and not (name=='cannot_handle' and args.reason=='several'):
        safe=parse_command(text)
        logging.getLogger('aimeal.intent').info('domain=shopping parser=llm selected=%s effective=%s policy=explicit_add',INTENTS[name],safe.intent)
        # Keep the LLM confirmation requirement when correcting its selected action.
        return replace(safe,engine='llm',selected_intent=INTENTS[name],policy_correction='explicit_add')
    quantity, unit = args.quantity, normalize_text(args.unit or "") or None
    if quantity is None and INTENTS[name] in ("add", "cart", "purchase", "update"):
        spoken, spoken_unit, _ = find_quantity(text)  # LLM이 '한 단'처럼 말한 수량을 빠뜨리는 일이 있음
        if spoken_unit:
            quantity, unit = spoken, spoken_unit
    if unit and unit not in UNITS.split("|"):
        unit = None
    return ParsedCommand(
        intent=INTENTS[name],
        raw=normalize_text(text),
        item=normalize_text(args.item or "") or None,
        quantity=quantity,
        unit=unit,
        amount=spoken_amount(text, args.amount) if name == "record_purchase" else None,
        target="cart" if args.target == "cart" else "planned",
        cart_mode="add" if args.more else "set",
        period=args.period if args.period in {p for p, _ in PERIODS} else None,
        notes=[args.reason] if args.reason else [],
        engine="llm",
        selected_intent=INTENTS[name],
    )
