"""가계부 도우미의 LLM 해석.

LLM은 기능과 값만 고릅니다. 금액 계산·조회는 reporting.py, 거래 찾기와 초안은 agent.py의 검증된 코드가 하고,
기록은 사용자가 확인한 뒤에만 저장합니다. 거래 내역 전체를 LLM에 보내지 않습니다.
"""
import re
from shared.chat_intent_policy import current_balance_requested, forecast_requested, record_interpretation
from calendar import monthrange
from datetime import date

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from shared.llm import LLMUnavailable, Turn, choose_tool, tool

from . import agent
from .reporting import SpendingReport, build_report
from .schemas import MAX_AMOUNT, MONTH_PATTERN

SYSTEM = """너는 식비 가계부 앱의 문장 해석기다. 사용자의 마지막 말에 맞는 기능 하나를 고른다.
- 오늘은 {today}({weekday}요일)이다. 날짜는 YYYY-MM-DD.
- 말하지 않은 값은 반드시 null. 금액·날짜·가게를 짐작하지 않는다.
- 앞에서 되물은 질문에 답한 것이면 앞 대화의 값과 합쳐 하나로 만든다. 이미 처리한 요청은 다시 하지 않는다.
- amount는 원 단위 정수. '삼만 오천 원'은 35000. 여러 금액을 말했어도 직접 더하지 않는다.
- title은 가게나 쓴 곳의 이름만, 사용자가 쓴 말 그대로. 없으면 무엇에 썼는지.
- 이미 쓴 돈만 record_expense. 쓸 예정이거나 안 쓴 돈은 기록하지 않는다.
- 환불·반품받은 것은 refund_expense, 잘못 적은 기록을 없애는 것은 cancel_expense.
- 지출을 묻는 말은 spending_report. 많이 쓴 곳은 store, 예산을 넘을지는 forecast, 나머지는 total.
- '이번 달 식비 얼마나 남았어', '잔액 알려줘'는 현재 잔액 조회로 spending_report/total이다. 월말 예상·예측을 명시한 질문에만 forecast를 사용한다.
- 서로 다른 지출이 둘 이상이면 cannot_handle(several), 식비·가계부와 상관없으면 unsupported, 뜻이 불분명하면 unclear."""


class _Args(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str | None = Field(None, max_length=50)
    amount: int | None = Field(None, ge=0)
    day: date | None = None
    month: str | None = Field(None, pattern=MONTH_PATTERN)
    expense_id: int | None = Field(None, ge=1)
    latest: bool | None = None
    period: str | None = None
    focus: str | None = None
    reason: str | None = None


_TITLE = {"title": {"type": ["string", "null"]}}
_AMOUNT = {"amount": {"type": ["integer", "null"]}}
_DAY = {"day": {"type": ["string", "null"], "description": "YYYY-MM-DD"}}
_WHICH = {"expense_id": {"type": ["integer", "null"], "description": "'거래 12번'이면 12"},
          "latest": {"type": ["boolean", "null"], "description": "'방금/마지막' 거래면 true"}}
TOOLS = [
    tool("record_expense", "쓴 돈 기록", {**_TITLE, **_AMOUNT, **_DAY}),
    tool("set_budget", "월 예산 설정·변경", {**_AMOUNT, "month": {"type": ["string", "null"], "description": "YYYY-MM"}}),
    tool("refund_expense", "기록한 지출을 환불받음", {**_TITLE, **_AMOUNT, **_DAY, **_WHICH}),
    tool("cancel_expense", "기록한 지출 취소", {**_TITLE, **_AMOUNT, **_DAY, **_WHICH}),
    tool("change_expense", "기록한 거래의 금액을 바꿈. amount는 바꿀 금액", {**_AMOUNT, "expense_id": _WHICH["expense_id"]}),
    tool("spending_report", "쓴 돈·남은 예산 조회, 이전 기간과 비교", {
        "period": {"type": ["string", "null"], "enum": ["day", "week", "month", None]},
        "day": {"type": ["string", "null"], "description": "조회할 기간에 들어 있는 날짜. 비교만 하면 오늘"},
        "focus": {"type": ["string", "null"], "enum": ["total", "store", "forecast", None]}}),
    tool("receipt_help", "영수증 사진 올리기나 영수증 거래 수정 문의"),
    tool("cannot_handle", "맞는 기능이 없음", {"reason": {"type": "string", "enum": ["several", "unsupported", "unclear"]}}),
]


def _clarify(message: str) -> "agent.AgentResponse":
    return agent.AgentResponse(status="clarify", message=message)


def _spent_on(text: str, args: _Args) -> date | None:
    """지출 날짜. 문장에 날짜가 있으면 규칙으로 계산한 값을 씀(LLM은 요일 계산을 틀릴 수 있음). 정할 수 없으면 None"""
    found = agent._day(text)
    if found is None and agent._VAGUE_DATE.search(text):
        return None
    return found or args.day or date.today()


def _record(text: str, args: _Args) -> "agent.AgentResponse":
    title = re.sub(r"\s+", " ", args.title or "").strip()
    if not args.amount:
        return _clarify("얼마를 썼는지 알려 주세요. 예: '12,000원'.")
    if not title:
        return _clarify("어디에 쓴 금액인지 알려 주세요. 예: '동네마트'.")
    day = _spent_on(text, args)
    if day is None:
        return _clarify("며칠에 쓴 금액인지 알려 주세요. 예: '12월 3일', '지난주 금요일'.")
    if day > date.today() or agent._FUTURE_DATE.search(text):
        return _clarify("미래 날짜의 지출은 기록할 수 없어요.")
    return agent.draft_expense(title, args.amount, day)


def _recorded(text: str, args: _Args, what: str) -> "agent.AgentResponse":
    """환불·취소: LLM이 정리한 값으로 짧은 문장을 만들어, 거래를 찾는 기존 규칙에 그대로 넘김"""
    if what == "환불받았어" and agent._NOT_YET.search(text):
        return agent._refund(text)
    day = agent._day(text) or args.day
    if args.expense_id:
        target = f"거래 {args.expense_id}번"
    elif args.latest and not args.title:
        target = "방금"
    else:
        target = " ".join(part for part in (day.isoformat() if day else "", args.title or "") if part)
    amount = f"{args.amount}원" if args.amount else ""
    return agent._refund(" ".join(part for part in (target, amount, what) if part))


def _by_store(label: str, report: SpendingReport) -> str:
    if not report.by_store:
        return f"{label}에는 기록한 지출이 없어요."
    top = ", ".join(f"{b.label} {b.amount:,}원" for b in report.by_store[:3])
    return f"{label}에 많이 쓴 곳은 {top} 순이에요. 전체 식비는 {report.spent:,}원이에요."


def _forecast(report: SpendingReport) -> str:
    today = date.today()
    days = monthrange(today.year, today.month)[1]
    expected = round(report.spent / today.day * days)
    gap = expected - (report.budget or 0)
    result = f"예산보다 {gap:,}원 많아요" if gap > 0 else f"예산 안이에요 ({-gap:,}원 남음)"
    return (f"{today.day}일 동안 {report.spent:,}원을 썼어요. 같은 속도로 쓰면 이번 달은 약 {expected:,}원이고, "
            f"{result}. 단순 계산이라 실제와 다를 수 있어요.")


def _report(args: _Args) -> "agent.AgentResponse":
    today = date.today()
    if args.focus == "forecast":
        report = build_report("month", today)
        return agent.AgentResponse(status="answer", message=_forecast(report), report=report.model_dump(mode="json"))
    period = args.period if args.period in ("day", "week", "month") else "month"
    anchor = args.day or today
    if anchor > today:
        anchor = today
    if args.focus == "store":
        report = build_report(period, anchor)
        message = _by_store(agent.period_label(period, anchor), report)
        return agent.AgentResponse(status="answer", message=message, report=report.model_dump(mode="json"))
    return agent.answer_report(period, anchor)


def handle(text: str, history: list[Turn]) -> "agent.AgentResponse":
    today = date.today()
    system = SYSTEM.format(today=today.isoformat(), weekday="월화수목금토일"[today.weekday()])
    name, raw_args = choose_tool(system, history, text, TOOLS)
    try:
        args = _Args.model_validate(raw_args)
    except ValidationError as error:
        raise LLMUnavailable("bad arguments") from error
    selected_focus=args.focus
    if current_balance_requested(text):
        record_interpretation('llm',name,'spending_report',selected_focus=selected_focus,effective_focus='balance',policy='current_balance')
        period,anchor=agent._period(text)
        return agent.answer_report(period,anchor,balance_first=True)
    if args.focus=='forecast' and not forecast_requested(text):
        args.focus='total'
    record_interpretation('llm',name,name,selected_focus=selected_focus,effective_focus=args.focus,
        policy='no_forecast_request' if selected_focus!=args.focus else None)
    args.amount = agent.spoken_amount(text, args.amount)
    if args.amount is not None and args.amount > MAX_AMOUNT:
        return _clarify("금액은 1억 원 이하로 입력해 주세요.")
    if name == "record_expense":
        return _record(text, args)
    if name == "set_budget":
        if args.amount is None:
            return _clarify("예산을 얼마로 할지 알려 주세요. 예: '40만원'.")
        return agent.draft_budget(args.month or today.strftime("%Y-%m"), args.amount)
    if name == "refund_expense":
        return _recorded(text, args, "환불받았어")
    if name == "cancel_expense":
        return _recorded(text, args, "취소해 줘")
    if name == "change_expense":
        return agent.draft_change(args.expense_id, args.amount)
    if name == "spending_report":
        return _report(args)
    if name == "receipt_help":
        return _clarify("영수증 사진 올리기와 영수증 거래 수정은 영수증 화면에서 할 수 있어요. 가계부와 장보기 기록이 함께 맞춰져요.")
    if args.reason == "several":
        return _clarify("한 번에 한 건씩 기록할 수 있어요. 먼저 기록할 지출 하나만 말씀해 주세요.")
    if args.reason == "unsupported":
        return _clarify("식비 조회와 지출 기록만 도와드릴 수 있어요. 예: '이번 달 어디에 많이 썼어?'")
    return _clarify("조금 더 자세히 말씀해 주세요. 예: '어제 동네마트에서 12,000원 썼어', '이번 달 식비 얼마 남았어?'")
