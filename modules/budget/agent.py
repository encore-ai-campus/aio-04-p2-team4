"""Conservative budget language layer. It drafts changes; the user confirms them."""
from datetime import date, timedelta
import re
import secrets
from threading import RLock
from time import monotonic
from typing import Any, Literal

from pydantic import BaseModel, Field

from shared.database import current_fridge
from shared.llm import LLMUnavailable, Turn

from .reporting import build_report
from .schemas import Expense, ExpenseCreate, ExpenseKind, ExpenseUpdate
from .service import ExpenseError, ExpenseNotFound, service


class AgentRequest(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    history: list[Turn] = Field(default=[], max_length=6)  # 앞서 나눈 대화. LLM이 이어서 이해할 때만 쓰고 저장하지 않음


class AgentResponse(BaseModel):
    status: Literal["answer", "confirmation", "clarify", "completed"]
    message: str
    token: str | None = None
    proposal: dict[str, Any] | None = None
    report: dict[str, Any] | None = None
    engine: Literal["llm", "rule"] = "rule"  # 문장을 해석한 방식


_pending: dict[str, tuple[float, dict[str, Any]]] = {}
_lock = RLock()
_ttl = 600


# 금액: 12,000원 · 1만 2천원 · 1만 2000원 · 만 2000원 · 만 이천 원. 음성 인식은 숫자와 한글을 섞어 적음
_DIGITS = {c: i for i, c in enumerate("일이삼사오육칠팔구", 1)}
_UNITS = {"천": 1000, "백": 100, "십": 10}
_NUM = r"(?:\d[\d,]*|[일이삼사오육칠팔구])"
_PART = rf"(?:(?:{_NUM}?\s*[천백십]\s*)+{_NUM}?|{_NUM})"
# 앞 글자에 붙은 한글은 금액이 아님: '우유만 2000원', '생선구이 만원'
_MONEY = re.compile(
    rf"(?<![\d,.가-힣])(?:{_PART}?\s*만(?:\s*{_PART})?|{_PART})\s*원"
    rf"|(?<![\d,.])\d[\d,]*\s*(?:만(?:\s*{_PART})?|천)?\s*원"
    rf"|(?<![\d,.])\d[\d,]*\s*(?:만(?:\s*\d+\s*천)?|천)"
)


def _section(text: str) -> int | None:
    """만 단위 아래 숫자: '2천' '이천오백' '2000' → 정수. 순서가 맞지 않으면 None"""
    total, number, last = 0, None, 10_000
    for token in re.findall(r"\d+|.", text):
        if token in _UNITS:
            if _UNITS[token] >= last:
                return None
            last = _UNITS[token]
            total += (1 if number is None else number) * last
            number = None
        elif number is not None:
            return None
        else:
            number = int(token) if token.isdigit() else _DIGITS[token]
    return total + (number or 0)


def _money(text: str) -> int | None:
    match = _MONEY.search(text)
    if not match:
        return None
    high, man, low = re.sub(r"[\s,원]", "", match.group()).rpartition("만")
    below = _section(low)
    if not man:
        return below
    above = _section(high) if high else 1
    if above is None or below is None or below >= 10_000:
        return None
    return above * 10_000 + below


def spoken_amount(text: str, guess: int | None) -> int | None:
    """LLM이 읽은 금액 확인: 문장에 금액이 하나뿐이면 규칙으로 읽은 값을 씀('만 이천 원'을 20,000원으로 답하는 일이 있음)"""
    if len(_MONEY.findall(text)) != 1 or re.search(r"짜리|씩|개당", text):
        return guess
    return _money(text) or guess


# 날짜: 2026-12-03 · 12월 3일 · 12/3 · 3일 · 3일 전 · (지난주) 금요일 · 어제
_FULL_DATE = re.compile(r"(?<!\d)(20\d{2})\s*(?:[-./]|년)\s*(\d{1,2})\s*(?:[-./]|월)\s*(\d{1,2})(?!\d)\s*일?")
_MONTH_DAY = re.compile(r"(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일|(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])")
_DAYS_AGO = re.compile(r"(?<!\d)(\d{1,3})\s*일\s*전|(이틀|사흘|나흘|일주일)\s*전")
_LAST_WEEK, _LAST_MONTH = r"(?:지난|저번)\s*주", r"(?:지난|저번)\s*달"
_WEEKDAY = re.compile(rf"(?:({_LAST_WEEK})|(이번\s*주))?\s*([월화수목금토일])요일")
_DAY_ONLY = re.compile(r"(?<!\d)(\d{1,2})\s*일(?!\s*(?:치|간|동안|분|용|차|권))")  # '3일치 반찬'은 날짜가 아님
_RELATIVE = {"오늘": 0, "어제": 1, "그저께": 2, "그제": 2}
_RELATIVE_WORD = re.compile("|".join(_RELATIVE))
_DATE_PATTERNS = (_FULL_DATE, _MONTH_DAY, _DAYS_AGO, _WEEKDAY, _DAY_ONLY, _RELATIVE_WORD)
_MONTH_ONLY = re.compile(r"(?<!\d)(\d{1,2})\s*월(?!\s*\d)")
# 날짜를 하루로 정할 수 없는 말: 오늘로 넘겨짚지 않고 되물음
_VAGUE_DATE = re.compile(
    rf"{_LAST_WEEK}|{_LAST_MONTH}|(?:며칠|몇\s*일|얼마)\s*전|주말|[일이삼사오육칠팔구십]+\s*월\s*[일이삼사오육칠팔구십]+\s*일|{_MONTH_ONLY.pattern}"
)
_FUTURE_DATE = re.compile(r"내일|모레|다음\s*(?:주|달)")


def _day(text: str, today: date | None = None) -> date | None:
    """문장에 적힌 하루. 날짜를 말하지 않았거나 하루로 정할 수 없으면 None. 없는 날짜(2월 30일)는 ValueError"""
    today = today or date.today()
    if match := _FULL_DATE.search(text):
        return date(*(int(part) for part in match.groups()))
    if match := _MONTH_DAY.search(text):
        month, day = (int(part) for part in match.groups() if part)
        found = date(today.year, month, day)
        # 1월에 '12월 30일'이라고 하면 지난해
        return found.replace(year=today.year - 1) if found > today + timedelta(days=180) else found
    if match := _DAYS_AGO.search(text):
        days = int(match.group(1)) if match.group(1) else {"이틀": 2, "사흘": 3, "나흘": 4, "일주일": 7}[match.group(2)]
        return today - timedelta(days=days)
    if match := _WEEKDAY.search(text):
        found = today - timedelta(days=today.weekday()) + timedelta(days="월화수목금토일".index(match.group(3)))
        if match.group(1) or (not match.group(2) and found > today):  # 그냥 '금요일'은 가장 최근 금요일
            found -= timedelta(days=7)
        return found
    if match := _DAY_ONLY.search(text):
        day = int(match.group(1))
        last_month = today.replace(day=1) - timedelta(days=1)
        if re.search(_LAST_MONTH, text) or (day > today.day and not re.search(r"이번\s*달", text)):
            return last_month.replace(day=day)
        return today.replace(day=day)
    if match := _RELATIVE_WORD.search(text):
        return today - timedelta(days=_RELATIVE[match.group()])
    return None


def _period(text: str, today: date | None = None) -> tuple[str, date]:
    today = today or date.today()
    if re.search(rf"{_LAST_MONTH}\s*(?:과|이랑|하고)\s*비교", text):
        return "month", today
    if re.search(rf"{_LAST_WEEK}\s*(?:와|랑|하고)\s*비교", text):
        return "week", today
    if (day := _day(text, today)) is not None:
        return "day", day
    if re.search(_LAST_MONTH, text):
        return "month", today.replace(day=1) - timedelta(days=1)
    if re.search(_LAST_WEEK, text):
        return "week", today - timedelta(days=7)
    if re.search(r"이번\s*주", text):
        return "week", today
    if match := _MONTH_ONLY.search(text):
        month = int(match.group(1))
        return "month", today if month == today.month else date(today.year - (month > today.month), month, 1)
    return "month", today


def _draft(kind: str, data: dict[str, Any], message: str) -> AgentResponse:
    token = secrets.token_urlsafe(24)
    with _lock:
        expired = [key for key, (until, _) in _pending.items() if until < monotonic()]
        for key in expired:
            del _pending[key]
        _pending[token] = (monotonic() + _ttl, {"kind": kind, **data, "_fridge": str(current_fridge() or "")})
    return AgentResponse(status="confirmation", message=message, token=token,
                         proposal={"kind": kind, **data})


def _without_date_and_money(text: str) -> str:
    text = _MONEY.sub(" ", text)
    for pattern in _DATE_PATTERNS:
        text = pattern.sub(" ", text)
    return re.sub(rf"{_LAST_WEEK}|{_LAST_MONTH}|이번\s*[주달]", " ", text)


# '동네 마트에서'처럼 띄어 쓴 가게 이름은 앞말까지 붙임. '친구랑 마트에서'·'퇴근하고 마트에서'의 앞말은 이름이 아님
_GENERIC_STORE = re.compile(r"마트|시장|가게|슈퍼|편의점|식당|카페|매장|백화점|정육점|빵집")


def _store(text: str) -> str | None:
    match = re.search(r"(?:([^\s,]+) )?([^\s,]+)에서", re.sub(r"\s+", " ", _without_date_and_money(text)).strip())
    if not match:
        return None
    before, name = match.groups()
    if before and _GENERIC_STORE.fullmatch(name) and not re.search(r"(?:랑|하고|이랑|고|서|에|는|은|을|를|도)$|^(?:나|내가|저|제가|또|방금|아까)$", before):
        return f"{before} {name}"
    return name


# ---- 환불·취소: 새 지출로 적지 않고, 기록한 거래를 찾아 취소하거나 금액을 줄임 ----
_REFUND = re.compile(r"환불|반품|돌려\s*받")
_NOT_YET = re.compile(r"(?:안|못)\s*(?:받|해|됐|돼|했)|신청|예정|받을|할\s*거|하려|가능|어떻게|될까|되나")
_REFUND_HELP = "환불받은 거래와 금액을 알려 주세요. 예: '어제 동네마트에서 12,000원 환불받았어'. 영수증으로 기록한 거래는 영수증 화면에서 정정해 주세요."


def _squash(text: str | None) -> str:
    return re.sub(r"[\s\W_]+", "", text or "").lower()


def _describe(expense: Expense) -> str:
    return f"{expense.spent_on.month}월 {expense.spent_on.day}일 {expense.item_name} {expense.amount:,}원"


def _find_recorded(text: str, amount: int | None) -> list[Expense]:
    """말한 거래 찾기: 거래 번호 → 이름(가장 길게 맞는 것) → 금액 → 날짜. 확실하지 않으면 여러 건을 돌려줌"""
    if match := re.search(r"(?:#|거래\s*)(\d+)\s*번?", text):
        expense = service.get_expense(int(match.group(1)))
        return [] if expense.cancelled or expense.amount is None else [expense]
    found = [e for e in service.repo.list_all_expenses() if e.counted and e.amount]
    if re.search(r"방금|마지막", text):
        return [max(found, key=lambda e: e.id)] if found else []
    spoken = _squash(_without_date_and_money(text))
    lengths = {e.id: max((len(key) for key in (_squash(e.item_name), _squash(e.site)) if key and key in spoken), default=0) for e in found}
    longest = max(lengths.values(), default=0)
    if longest:
        found = [e for e in found if lengths[e.id] == longest]
    elif re.sub(r"환불|반품|돌려|지출|결제|거래|금액|기록|취소|전액|일부|받았어요?|받음|받았다|했어요?|해\s*줘요?|줘|을|를|에", "", spoken):
        return []  # 이름을 말했는데 같은 이름이 없으면 금액만 보고 짐작하지 않음
    elif amount is None:
        return []
    if amount is not None and any(e.amount == amount for e in found):
        found = [e for e in found if e.amount == amount]
    day = _day(text)
    if day is not None:  # 산 날이면 그날 거래, 환불받은 날이면 그 전에 산 거래
        found = [e for e in found if e.spent_on == day] or [e for e in found if e.spent_on <= day]
    return found


def _refund(text: str) -> AgentResponse:
    is_refund = bool(_REFUND.search(text))
    if is_refund and _NOT_YET.search(text):
        return AgentResponse(status="clarify", message="아직 환불받지 않았다면 그대로 두고, 환불받은 뒤에 알려 주세요. 예: '동네마트에서 12,000원 환불받았어'.")
    amount = _money(text)
    found = _find_recorded(text, amount)
    if amount is not None and found and all(amount > e.amount for e in found):
        return AgentResponse(status="clarify", message=f"기록한 금액보다 커요. 기록: {_describe(max(found, key=lambda e: e.amount))}. 금액을 다시 확인해 주세요.")
    found = [e for e in found if amount is None or e.amount >= amount]
    if not found:
        return AgentResponse(status="clarify", message="해당하는 지출 기록을 찾지 못해서 아무것도 바꾸지 않았어요. " + _REFUND_HELP)
    if len(found) > 1:
        recent = sorted(found, key=lambda e: (e.spent_on, e.id), reverse=True)[:3]
        choices = ", ".join(f"거래 {e.id}번({_describe(e)})" for e in recent)
        return AgentResponse(status="clarify", message=f"어느 거래인가요? {choices}. 예: '거래 {recent[0].id}번 {'환불받았어' if is_refund else '취소해 줘'}'.")
    expense = found[0]
    if expense.receipt_id is not None:
        return AgentResponse(status="clarify", message=f"{_describe(expense)}은 영수증으로 기록한 거래예요. 영수증 화면에서 정정하거나 취소해 주세요. 장보기 기록도 함께 맞춰져요.")
    after = expense.amount - amount if is_refund and amount is not None else 0
    if not is_refund and amount is not None and amount != expense.amount:
        return AgentResponse(status="clarify", message=f"금액이 같은 거래가 없어요. 비슷한 기록: {_describe(expense)}.")
    data = {"expense_id": expense.id, "before": expense.amount, "after": after}
    if after:
        return _draft("refund", data, f"{_describe(expense)} 중 {amount:,}원을 환불받았나요? 지출을 {after:,}원으로 줄일게요.")
    what = "전액 환불로 처리할까요?" if is_refund else "취소할까요?"
    extra = " 장보기 구매 수량도 되돌려요." if expense.kind is ExpenseKind.shopping else ""
    return _draft("refund", data, f"{_describe(expense)}을 {what} 지출 합계에서 빠져요.{extra}")


def _apply_refund(action: dict[str, Any]) -> AgentResponse:
    expense = service.get_expense(action["expense_id"])
    if expense.cancelled or expense.amount != action["before"]:
        return AgentResponse(status="clarify", message="그사이 거래가 바뀌어서 반영하지 않았어요. 거래 내역을 확인하고 다시 말씀해 주세요.")
    if action["after"]:
        note = f"환불 {action['before'] - action['after']:,}원"
        memo = f"{expense.memo}, {note}" if expense.memo else note
        expense = service.update_expense(expense.id, ExpenseUpdate(amount=action["after"], memo=memo if len(memo) <= 100 else expense.memo))
        return AgentResponse(status="completed", message=f"{expense.item_name} 지출을 {expense.amount:,}원으로 줄였어요.")
    if expense.kind is ExpenseKind.shopping:
        from modules.shopping.service import service as shopping_service  # 순환 import 방지

        shopping_service.cancel_purchase(expense.id)
    else:
        service.cancel_expense(expense.id)
    return AgentResponse(status="completed", message=f"{expense.item_name} {expense.amount:,}원을 지출에서 뺐어요.")


def draft_expense(title: str, amount: int, day: date) -> AgentResponse:
    return _draft("create", {"item_name": title, "amount": amount, "spent_on": day.isoformat()},
                  f"{day.isoformat()} {title} 지출 {amount:,}원을 기록할까요? 영수증에 이미 기록된 거래라면 취소해 주세요.")


def draft_budget(month: str, amount: int) -> AgentResponse:
    return _draft("budget", {"month": month, "amount": amount}, f"{month} 예산을 {amount:,}원으로 저장할까요?")


def draft_change(expense_id: int | None, amount: int | None) -> AgentResponse:
    if expense_id is None or amount is None:
        return AgentResponse(status="clarify", message="직접 기록 거래 번호와 바꿀 금액을 알려 주세요. 예: '거래 12번 15,000원으로 수정'.")
    expense = service.get_expense(expense_id)
    if expense.receipt_id or expense.cancelled:
        return AgentResponse(status="clarify", message="이 거래는 가계부에서 바로 수정할 수 없어요. 영수증 거래라면 영수증 화면에서 정정해 주세요.")
    return _draft("update", {"expense_id": expense.id, "amount": amount},
                  f"{expense.item_name} 지출을 {amount:,}원으로 수정할까요?")


def period_label(period: str, anchor: date) -> str:
    today = date.today()
    if period == "day":
        return "오늘" if anchor == today else f"{anchor.month}월 {anchor.day}일"
    if period == "week":
        return "이번 주" if anchor.isocalendar()[:2] == today.isocalendar()[:2] else "해당 주"
    return "이번 달" if (anchor.year, anchor.month) == (today.year, today.month) else f"{anchor.year}년 {anchor.month}월"


def answer_report(period: str, anchor: date, *, balance_first=False) -> AgentResponse:
    report = build_report(period, anchor)
    label = period_label(period, anchor)
    difference = f"{abs(report.change):,}원 {'더 썼어요' if report.change > 0 else '덜 썼어요'}" if report.change else "같은 금액이에요"
    message = f"{label} 식비는 {report.spent:,}원이에요. 이전 같은 기간과 비교하면 {difference}."
    if report.remaining is not None:
        if balance_first:
            message=f"{label} 남은 식비는 {report.remaining:,}원이에요. 예산 {report.budget:,}원 중 {report.spent:,}원을 썼어요."
        else:
            message += f" 남은 월 예산은 {report.remaining:,}원이에요."
    if report.unpriced_count:
        message += f" 금액을 입력하지 않은 구매 {report.unpriced_count}건은 합계에서 제외했어요."
    return AgentResponse(status="answer", message=message, report=report.model_dump(mode="json"))


def handle(text: str, history: list[Turn] | None = None) -> AgentResponse:
    """LLM으로 해석하고, 쓸 수 없으면 규칙으로 해석합니다. 어느 쪽이든 확인 전에는 저장하지 않습니다."""
    from . import llm_agent  # 순환 import 방지

    text = re.sub(r"\s+", " ", text).strip()
    if text:
        try:
            return llm_agent.handle(text, history or []).model_copy(update={"engine": "llm"})
        except LLMUnavailable:
            pass
    return handle_by_rule(text)


def handle_by_rule(text: str) -> AgentResponse:
    if not text:
        return AgentResponse(status="clarify", message="내용을 말씀해 주세요.")
    from shared.chat_intent_policy import current_balance_requested, record_interpretation
    balance=current_balance_requested(text)
    record_interpretation('rule','rule_handler','spending_report' if balance else 'rule_handler',effective_focus='balance' if balance else None)
    if balance: return answer_report(*_period(text),balance_first=True)
    parsed_amount = _money(text)
    if parsed_amount is not None and parsed_amount > 100_000_000:
        return AgentResponse(status="clarify", message="금액은 1억 원 이하로 입력해 주세요.")
    if _REFUND.search(text) or "취소" in text:
        return _refund(text)
    if "영수증" in text or "명세서" in text:
        if any(word in text for word in ("수정", "정정", "바꿔")):
            return AgentResponse(status="clarify", message="영수증으로 기록한 결제액은 해당 영수증 확인 화면에서 정정해 주세요. 가계부와 장보기 기록이 함께 맞춰져요.")
        return AgentResponse(status="answer", message="영수증 사진은 영수증 화면에서 올려 주세요. 인식 결과를 확인·확정하면 결제 총액 1건이 가계부에 반영돼요.")
    if any(word in text for word in ("수정", "정정", "바꿔")) and "예산" not in text:  # 예산 변경은 아래에서 처리
        match = re.search(r"(?:#|거래\s*)(\d+)\s*번?", text)
        amount = _money(text)
        return draft_change(int(match.group(1)) if match else None, amount)
    if any(word in text for word in ("예산",)) and any(word in text for word in ("설정", "저장", "바꿔", "변경", "수정")):
        amount = _money(text)
        if amount is None:
            return AgentResponse(status="clarify", message="예산 금액을 알려 주세요. 예: '이번 달 예산 40만원으로 설정'.")
        return draft_budget(date.today().strftime("%Y-%m"), amount)
    if any(word in text for word in ("썼어", "썼다", "지출", "결제", "기록해", "기록해줘")) and _money(text) is not None:
        amount = _money(text)
        day = _day(text)
        if (day is None and _FUTURE_DATE.search(text)) or (day is not None and day > date.today()):
            return AgentResponse(status="clarify", message="미래 날짜의 지출은 기록할 수 없어요.")
        if day is None:
            if _VAGUE_DATE.search(text):
                return AgentResponse(status="clarify", message="며칠에 쓴 금액인지 알려 주세요. 예: '12월 3일에 시장에서 8,000원 썼어', '지난주 금요일에 마트에서 2만원 썼어'.")
            day = date.today()  # 날짜를 말하지 않으면 오늘
        title = _store(text)
        if title is None:
            cleaned = re.sub(r"썼어|썼다|지출|결제|기록해줘|기록해|해줘|했어|에(?=\s|$)", " ", _without_date_and_money(text))
            title = re.sub(r"\s+", " ", cleaned).strip(" .,")
        if not title or len(title) > 50:
            return AgentResponse(status="clarify", message="무엇에 쓴 금액인지 알려 주세요. 예: '어제 동네마트에서 12,000원 썼어'.")
        return draft_expense(title, amount, day)
    if any(word in text for word in ("얼마", "남았", "리포트", "비교", "소비", "지출", "썼", "합계")):
        return answer_report(*_period(text))
    return AgentResponse(status="clarify", message="식비 조회나 지출 기록을 도와드릴게요. 예: '이번 달 식비 얼마 썼어?', '어제 동네마트에서 12,000원 썼어'.")


def confirm(token: str) -> AgentResponse:
    with _lock:
        pending = _pending.pop(token, None)
    if not pending or pending[0] < monotonic() or pending[1].get("_fridge") != str(current_fridge() or ""):
        # 시간이 지났거나 다른 냉장고(다른 로그인)에서 만든 확인이면 실행하지 않음
        return AgentResponse(status="clarify", message="확인 시간이 지났어요. 내용을 다시 말씀해 주세요.")
    action = pending[1]
    return apply_proposal(action)


def apply_proposal(action: dict[str, Any], *, result_refs=None) -> AgentResponse:
    """Execute a server-validated proposal; common chat owns durable authorization."""
    kind = action["kind"]
    if kind == "create":
        expense = service.add_manual(ExpenseCreate(item_name=action["item_name"], amount=action["amount"], spent_on=action["spent_on"]))
        if result_refs is not None: result_refs[:]=[{'id':expense.id,'name':expense.item_name,'kind':'expense'}]
        return AgentResponse(status="completed", message=f"{expense.item_name} {expense.amount:,}원을 기록했어요.")
    if kind == "update":
        expense = service.update_expense(action["expense_id"], ExpenseUpdate(amount=action["amount"]))
        if result_refs is not None: result_refs[:]=[{'id':expense.id,'name':expense.item_name,'kind':'expense'}]
        return AgentResponse(status="completed", message=f"{expense.item_name} 지출을 {expense.amount:,}원으로 수정했어요.")
    if kind == "refund":
        return _apply_refund(action)
    summary = service.set_budget(action["month"], action["amount"])
    return AgentResponse(status="completed", message=f"{summary.month} 예산을 {summary.budget:,}원으로 저장했어요.")
