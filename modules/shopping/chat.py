"""대화형 장보기 흐름.

llm_parser.interpret()(LLM)나 parser.parse_command()(규칙)가 문장을 해석하고, 이 파일은 되묻기·확인 대기·응답 문장을 만들며,
실제 저장은 service.ShoppingService의 함수로만 합니다.

경계: 에이밀 안의 기록만 다룹니다. 쇼핑몰 장바구니·주문을 조회하거나 바꾸지 않습니다.
"""
import re
import secrets
from dataclasses import asdict
from datetime import date, datetime, timedelta

from modules.budget.service import service as budget_service
from shared.llm import LLMUnavailable, Turn
from shared.database import transactional, current_user_id

from .llm_parser import interpret
from .parser import ParsedCommand, parse_command
from .repository import PendingAction
from .schemas import (
    ChatChoice,
    ChatConfirmation,
    ChatResponse,
    ConfirmResult,
    ItemSource,
    ParsedCommandOut,
    ShoppingItem,
    ShoppingItemCreate,
    ShoppingItemUpdate,
)
from .service import DEFAULT_UNIT, ShoppingError, ShoppingItemNotFound, ShoppingService, fmt_qty, service

CONFIRM_TTL = timedelta(minutes=10)
EXAMPLES = (
    "예: '두부 1모 더 담았어', '우유 2팩 샀어', "
    "'아직 뭐 사야 해?', '대파는 보류해 줘', '지난주에 뭐 샀어?'"
)
PERIOD_LABELS = {
    "today": "오늘",
    "yesterday": "어제",
    "day_before_yesterday": "그저께",
    "this_week": "이번 주",
    "last_week": "지난주",
    "this_month": "이번 달",
    "last_month": "지난달",
    "recent_7": "최근 7일",
    None: "이번 달",
}


def period_range(period: str | None, today: date | None = None) -> tuple[date, date]:
    """조회 기간 (시작일, 종료일). 주는 월요일 시작. 기간을 말하지 않으면 이번 달."""
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    if period == "today":
        return today, today
    if period == "yesterday":
        d = today - timedelta(days=1)
        return d, d
    if period == "day_before_yesterday":
        d = today - timedelta(days=2)
        return d, d
    if period == "this_week":
        return monday, today
    if period == "last_week":
        return monday - timedelta(days=7), monday - timedelta(days=1)
    if period == "last_month":
        end = first - timedelta(days=1)
        return end.replace(day=1), end
    if period == "recent_7":
        return today - timedelta(days=6), today
    return first, today


class ChatTokenNotFound(Exception):
    pass


class ChatTokenConflict(Exception):
    pass


# ---- 조사 ----


def _has_batchim(word: str) -> bool | None:
    if not word:
        return None
    last = word[-1]
    if "가" <= last <= "힣":
        return (ord(last) - 0xAC00) % 28 != 0
    if last.isdigit():
        return last in "013678"
    return None


def josa(word: str, with_batchim: str, without: str) -> str:
    has = _has_batchim(word)
    if has is None:
        return f"{word}{with_batchim}({without})"
    return word + (with_batchim if has else without)


def ro(word: str) -> str:
    """'개로', '팩으로', '1L로'"""
    last = word[-1:] if word else ""
    if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 not in (0, 8):  # 받침 있고 ㄹ이 아님
        return word + "으로"
    return word + "로"


def q(value: float, unit: str) -> str:
    return f"{fmt_qty(value)}{unit}"


# ---- 처리 ----


class ShoppingChat:
    def __init__(self, svc: ShoppingService) -> None:
        self.svc = svc

    def _resp(self, cmd: ParsedCommand, status: str, message: str, **extra) -> ChatResponse:
        parsed = ParsedCommandOut(
            intent=cmd.intent, site=cmd.site, item=cmd.item, quantity=cmd.quantity, unit=cmd.unit, amount=cmd.amount
        )
        return ChatResponse(status=status, message=message, parsed=parsed, engine=cmd.engine, **extra)

    def _preview(self, cmd: ParsedCommand, item: ShoppingItem | None, message: str, summary: list[str]) -> ChatResponse:
        """LLM이 해석한 변경은 저장하지 않고 먼저 보여 줍니다. 확인하면 같은 명령을 그대로 실행합니다."""
        action = self._new_pending("command", item, None, None, {"command": asdict(cmd)})
        return self._resp(
            cmd,
            "needs_confirmation",
            message,
            confirmation=ChatConfirmation(token=action.token, summary=summary, expires_at=action.expires_at),
            items=[item] if item else [],
        )

    def _choices(self, items: list[ShoppingItem]) -> list[ChatChoice]:
        return [
            ChatChoice(item_id=i.id, label=f"{i.name} (계획 {q(i.planned_qty, i.unit)}, 구매 {q(i.purchased_qty, i.unit)})")
            for i in items
        ]

    def handle(
        self, text: str, item_id: int | None = None, request_id: str | None = None, history: list[Turn] | None = None
    ) -> ChatResponse:
        try:
            cmd = interpret(text, history or [])
        except LLMUnavailable:
            cmd = parse_command(text)
        return self._run(cmd, item_id, request_id, confirmed=cmd.engine == "rule")

    def _run(self, cmd: ParsedCommand, item_id: int | None, request_id: str | None, confirmed: bool) -> ChatResponse:
        again = "알려 주세요." if cmd.engine == "llm" else "넣어 다시 말씀해 주세요."  # LLM은 앞말과 이어서 이해함
        # 마트 구분 기능을 없앰: 문장에 마트 이름이 있어도 무시하고 하나의 목록으로 처리
        cmd.site, cmd.site_conflict = None, False

        if cmd.intent == "unknown" and "several" in cmd.notes:
            return self._resp(cmd, "needs_clarification", "한 번에 한 품목씩 기록할 수 있어요. 먼저 기록할 품목 하나만 말씀해 주세요.")
        if cmd.intent == "unknown" and "unsupported" in cmd.notes:
            return self._resp(cmd, "not_understood", f"장보기 기록과 조회만 도와드릴 수 있어요. {EXAMPLES}")
        if cmd.intent == "unknown":
            return self._resp(cmd, "not_understood", f"아직 이해하지 못한 문장이에요. 다시 입력해 주세요. {EXAMPLES}")
        if cmd.intent == "purchase_cancel":
            return self._resp(cmd, "info", "구매 기록 취소는 장보기 화면의 '구매 기록'에서 해당 기록의 취소 버튼으로 해 주세요.")
        if cmd.intent == "query":
            return self._query(cmd)
        if cmd.intent == "history":
            return self._history(cmd)
        if cmd.intent in ("hold", "unhold"):
            return self._hold(cmd, item_id, confirmed)

        if not cmd.item and item_id is None:
            return self._resp(cmd, "needs_clarification", "어떤 품목인지 함께 말씀해 주세요.")
        if cmd.intent in ("add", "cart", "purchase", "update") and cmd.quantity is None:
            return self._resp(cmd, "needs_clarification", f"수량이 빠졌어요. 예: '{cmd.item or '두부'} 2개'처럼 수량을 {again}")
        if cmd.intent in ("add", "purchase") and cmd.quantity == 0:
            return self._resp(cmd, "needs_clarification", "수량은 0보다 커야 해요.")

        if cmd.intent == "add":
            return self._add(cmd, confirmed)

        # 기존 항목 찾기
        if item_id is not None:
            try:
                item = self.svc.get_item(item_id)
            except ShoppingItemNotFound:
                return self._resp(cmd, "needs_clarification", "선택한 항목을 찾을 수 없어요. 목록을 새로고침해 주세요.")
        else:
            found = self.svc.find_by_name(cmd.item or "")
            if len(found) > 1:
                return self._resp(
                    cmd, "needs_clarification", "같은 이름의 항목이 여러 개예요. 어느 항목인지 골라 주세요.", choices=self._choices(found)
                )
            if not found:
                return self._resp(cmd, "needs_clarification",
                                  f"에이밀 기록에 {cmd.item} 항목이 없어요. 먼저 '품목 + 수량 + 추가해줘'로 추가해 주세요.")
            item = found[0]

        if cmd.unit and cmd.unit != item.unit:
            return self._resp(
                cmd,
                "needs_clarification",
                f"{item.name}의 기록 단위는 '{item.unit}'이에요. {item.unit} 기준 수량으로 다시 말씀해 주세요.",
                items=[item],
            )

        if not confirmed and cmd.intent in ("cart", "update"):
            return self._preview_quantity(cmd, item)
        if cmd.intent == "cart":
            return self._cart(cmd, item, request_id)
        if cmd.intent == "update":
            return self._update(cmd, item)
        if cmd.intent == "purchase":
            return self._ask_purchase(cmd, item)
        if cmd.intent == "delete":
            return self._ask_delete(cmd, item)
        return self._resp(cmd, "not_understood", f"아직 처리할 수 없는 요청이에요. {EXAMPLES}")

    # ---- 의도별 ----

    def _preview_quantity(self, cmd: ParsedCommand, item: ShoppingItem) -> ChatResponse:
        qty = cmd.quantity or 0
        cart = cmd.intent == "cart" or cmd.target == "cart"
        adding = cmd.intent == "cart" and cmd.cart_mode == "add"
        if qty <= 0 and (adding or not cart):
            return self._resp(cmd, "needs_clarification", "수량은 0보다 커야 해요.")
        before = item.cart_qty if cart else item.planned_qty
        after = round(before + qty, 2) if adding else qty
        kind = "장바구니에 담은 수량" if cart else "계획 수량"
        summary = [f"{kind}: {q(before, item.unit)} → {q(after, item.unit)}"]
        return self._preview(cmd, item, f"{item.name}의 {josa(kind, '을', '를')} {ro(q(after, item.unit))} 기록할까요?", summary)

    def _add(self, cmd: ParsedCommand, confirmed: bool) -> ChatResponse:
        assert cmd.quantity is not None
        try:
            data = ShoppingItemCreate(
                name=cmd.item or "", planned_qty=cmd.quantity, unit=cmd.unit, source=ItemSource.chat
            )
            same = [] if confirmed else self.svc.find_by_name(data.name, pending_only=True)
            if not confirmed and not same:
                what = f"{data.name} {q(cmd.quantity, cmd.unit or DEFAULT_UNIT)}"
                return self._preview(
                    cmd, None, f"장보기에 {josa(what, '을', '를')} 추가할까요?", [f"살 것에 추가: {what}"]
                )
            item, created = (same[0], False) if same else self.svc.add_item(data)
        except (ShoppingError, ValueError) as error:
            return self._resp(cmd, "needs_clarification", str(error))
        if not created:
            return self._resp(
                cmd,
                "info",
                f"장보기에 {item.name}{'이' if _has_batchim(item.name) else '가'} 이미 있어요 "
                f"(계획 {q(item.planned_qty, item.unit)}). 계획 수량을 바꾸려면 "
                f"'{item.name} 계획 {q(cmd.quantity, item.unit)}로 바꿔줘'라고 말씀해 주세요.",
                items=[item],
            )
        return self._resp(
            cmd, "done", f"장보기에 {josa(item.name + ' ' + q(item.planned_qty, item.unit), '을', '를')} 추가했어요.", items=[item]
        )

    def _cart(self, cmd: ParsedCommand, item: ShoppingItem, request_id: str | None) -> ChatResponse:
        unit = item.unit
        if cmd.cart_mode == "add":
            if not cmd.quantity:
                return self._resp(cmd, "needs_clarification", "더 담은 수량은 0보다 커야 해요.")
            item, before = self.svc.add_to_cart(item.id, cmd.quantity, request_id)
            message = (
                f"말씀해주신 기준으로 장바구니에 담은 {item.name} 수량을 "
                f"{q(before, unit)} → {ro(q(item.cart_qty, unit))} 에이밀에 기록했어요."
            )
        else:
            item = self.svc.set_cart(item.id, cmd.quantity or 0)
            message = f"말씀해주신 기준으로 장바구니 수량을 {item.name} {ro(q(item.cart_qty, unit))} 에이밀에 기록했어요."
        base = "계획한" if item.purchased_qty == 0 else "아직 구매할"
        diff = round(item.remaining_to_buy - item.cart_qty, 2)
        if diff > 0:
            message += f" {base} {q(item.remaining_to_buy, unit)}보다 {q(diff, unit)} 적습니다."
        elif diff < 0:
            message += f" {base} {q(item.remaining_to_buy, unit)}보다 {q(-diff, unit)} 많습니다."
        else:
            message += f" {base} 수량만큼 담았어요."
        message += " 아직 구매 완료로 기록하지 않았어요."
        return self._resp(cmd, "done", message, items=[item])

    def _update(self, cmd: ParsedCommand, item: ShoppingItem) -> ChatResponse:
        qty = cmd.quantity or 0
        if cmd.target == "cart":
            item = self.svc.set_cart(item.id, qty)
            return self._resp(
                cmd, "done", f"장바구니 확인 수량을 {item.name} {ro(q(qty, item.unit))} 바꿨어요.", items=[item]
            )
        if qty <= 0:
            return self._resp(cmd, "needs_clarification", "계획 수량은 0보다 커야 해요. 항목을 지우려면 '빼줘'라고 말씀해 주세요.")
        item = self.svc.update_item(item.id, ShoppingItemUpdate(planned_qty=qty))
        return self._resp(
            cmd, "done", f"{item.name} 계획 수량을 {ro(q(qty, item.unit))} 바꿨어요. 남은 구매 수량은 {q(item.remaining_to_buy, item.unit)}이에요.", items=[item]
        )

    def _new_pending(
        self, kind: str, item: ShoppingItem | None, quantity: float | None, amount: int | None, result: dict | None = None
    ) -> PendingAction:
        now = datetime.now()
        action = PendingAction(
            token=secrets.token_urlsafe(16),
            kind=kind,
            item_id=item.id if item else 0,
            quantity=quantity,
            amount=amount,
            created_at=now,
            expires_at=now + CONFIRM_TTL,
            result={**(result or {}),'_ownerUserId':str(current_user_id() or '')},
        )
        self.svc.repo.add_pending(action)
        return action

    def _ask_purchase(self, cmd: ParsedCommand, item: ShoppingItem) -> ChatResponse:
        qty = cmd.quantity or 0
        action = self._new_pending("purchase", item, qty, cmd.amount)
        after = round(item.purchased_qty + qty, 2)
        summary = [
            f"구매 완료: {q(item.purchased_qty, item.unit)} → {q(after, item.unit)}",
            f"남은 구매 수량: {q(item.remaining_to_buy, item.unit)} → {q(max(item.planned_qty - after, 0), item.unit)}",
            f"결제 금액: {cmd.amount:,}원 (가계부에 반영)" if cmd.amount is not None else "결제 금액: 미입력 (가계부 지출에는 넣지 않음)",
        ]
        if after > item.planned_qty:
            summary.append(f"계획 수량({q(item.planned_qty, item.unit)})보다 많이 산 것으로 기록돼요.")
        return self._resp(
            cmd,
            "needs_confirmation",
            f"{josa(item.name + ' ' + q(qty, item.unit), '을', '를')} 구매 완료로 기록할까요?",
            confirmation=ChatConfirmation(token=action.token, summary=summary, expires_at=action.expires_at),
            items=[item],
        )

    def _ask_delete(self, cmd: ParsedCommand, item: ShoppingItem) -> ChatResponse:
        action = self._new_pending("delete", item, None, None)
        return self._resp(
            cmd,
            "needs_confirmation",
            f"장보기에서 {josa(item.name, '을', '를')} 삭제할까요?",
            confirmation=ChatConfirmation(
                token=action.token,
                summary=[f"{item.name} (계획 {q(item.planned_qty, item.unit)}) 항목 삭제", "이미 기록한 구매·가계부 거래는 남아요."],
                expires_at=action.expires_at,
            ),
            items=[item],
        )

    def _hold_note(self, held: list[ShoppingItem]) -> str:
        if not held:
            return ""
        return "\n보류 중: " + ", ".join(f"{i.name} {q(i.remaining_to_buy, i.unit)}" for i in held)

    def _query(self, cmd: ParsedCommand) -> ChatResponse:
        items = self.svc.list_items().items
        if cmd.item:
            items = [i for i in items if cmd.item.casefold() in i.name.casefold()]
        pending = [i for i in items if not i.done and not i.on_hold]
        held = [i for i in items if not i.done and i.on_hold]
        what = f"{cmd.item} " if cmd.item else ""
        if not pending:
            return self._resp(
                cmd, "info", f"에이밀 기록상 아직 구매할 {what}항목이 없어요." + self._hold_note(held), items=items
            )

        listed = ", ".join(
            f"{i.name} {q(i.remaining_to_buy, i.unit)}"
            + (f"(장바구니 {q(i.cart_qty, i.unit)}, {q(i.to_add_to_cart, i.unit)} 더 담기)" if i.cart_qty else "")
            for i in pending
        )
        lines = [f"에이밀 기록상 아직 구매할 것은 {listed}입니다."]
        return self._resp(cmd, "info", "\n".join(lines) + self._hold_note(held), items=pending)

    def _history(self, cmd: ParsedCommand) -> ChatResponse:
        """에이밀에 기록한 구매만 답합니다. 쇼핑몰 주문 내역을 조회하지 않습니다."""
        start, end = period_range(cmd.period)
        records = budget_service.list_purchases(start, end)
        if cmd.item:
            records = [r for r in records if cmd.item.casefold() in r.item_name.casefold()]
        label = PERIOD_LABELS.get(cmd.period, "이번 달")
        span = f"{start.month}/{start.day}" if start == end else f"{start.month}/{start.day}~{end.month}/{end.day}"
        if not records:
            return self._resp(
                cmd, "info", f"에이밀에 기록된 {label}({span}) 구매가 없어요. 쇼핑몰 주문 내역은 확인하지 않아요."
            )
        lines = [f"에이밀 기록상 {label}({span}) 산 것은 다음과 같아요."]
        for r in records:
            price = f"{r.amount:,}원" if r.amount is not None else "금액 미입력"
            lines.append(f"· {r.spent_on.month}/{r.spent_on.day} {r.item_name} {q(r.quantity or 0, r.unit or '')} ({price})")
        return self._resp(cmd, "info", "\n".join(lines))

    def _hold(self, cmd: ParsedCommand, item_id: int | None, confirmed: bool) -> ChatResponse:
        """보류 / 다시 살 것에 넣기. 삭제·구매 완료가 아닙니다(언제든 되돌릴 수 있음)."""
        holding = cmd.intent == "hold"
        if item_id is not None:
            try:
                candidates = [self.svc.get_item(item_id)]
            except ShoppingItemNotFound:
                return self._resp(cmd, "needs_clarification", "선택한 항목을 찾을 수 없어요. 목록을 새로고침해 주세요.")
        else:
            if not cmd.item:
                held = [i for i in self.svc.list_items().items if not i.done and i.on_hold]
                if holding and held and re.search(r"(뭐|뭘|목록|보여|알려|\?)", cmd.raw):
                    return self._resp(cmd, "info", "에이밀 기록상 보류 중인 항목이에요." + self._hold_note(held), items=held)
                return self._resp(cmd, "needs_clarification", "어떤 품목인지 함께 말씀해 주세요. 예: '대파는 보류해 줘'")
            candidates = [i for i in self.svc.find_by_name(cmd.item) if not i.done and i.on_hold != holding]
        if len(candidates) > 1:
            return self._resp(
                cmd, "needs_clarification", "같은 이름의 항목이 여러 개예요. 어느 항목인지 골라 주세요.", choices=self._choices(candidates)
            )
        if not candidates:
            state = "살 것" if holding else "보류"
            return self._resp(cmd, "needs_clarification", f"에이밀 '{state}' 목록에 {cmd.item} 항목이 없어요.")
        if not confirmed:
            item = candidates[0]
            ask = "보류할까요?" if holding else "다시 살 것에 넣을까요?"
            change = "살 것 → 보류" if holding else "보류 → 살 것"
            return self._preview(cmd, item, f"{josa(item.name, '을', '를')} {ask}", [change])
        item = self.svc.set_hold(candidates[0].id, holding)
        if holding:
            message = f"{josa(item.name, '을', '를')} 보류했어요. '살 것' 맨 아래 보류 영역에 있어요. 삭제하거나 구매 완료로 기록하지 않았어요."
        else:
            message = f"보류했던 {josa(item.name + ' ' + q(item.remaining_to_buy, item.unit), '을', '를')} 다시 '살 것'에 넣었어요."
        return self._resp(cmd, "done", message, items=[item])

    def _cart_note(self, i: ShoppingItem) -> str:
        if i.cart_qty <= 0:
            return f"{josa(i.name, '은', '는')} 장바구니에 담았다고 확인한 기록이 없어요."
        if i.to_add_to_cart > 0:
            return (
                f"{josa(i.name, '은', '는')} 장바구니에 담았다고 확인한 수량이 {josa(q(i.cart_qty, i.unit), '이라', '라')} "
                f"{josa(q(i.to_add_to_cart, i.unit), '을', '를')} 더 담아야 합니다."
            )
        return f"{josa(i.name, '은', '는')} 남은 수량만큼 장바구니에 담았다고 확인했어요 ({q(i.cart_qty, i.unit)})."

    # ---- 확인 / 취소 ----

    @transactional
    def confirm(self, token: str, *, common_context=None) -> ConfirmResult:
        with self.svc.repo.lock:
            action = self.svc.repo.get_pending(token,for_update=True)
            if action is None:
                raise ChatTokenNotFound(token)
            owner=action.result.get('_ownerUserId')
            if owner and owner!=str(current_user_id() or ''):
                raise ChatTokenConflict('이 확인 요청을 실행할 수 없어요.')
            common=action.result.get('_commonContext')
            if common and common!=common_context:
                raise ChatTokenConflict('이 요청은 원래 대화의 확인 버튼에서 처리해 주세요.')
            if action.status == "applied":
                return ConfirmResult(
                    status="already_applied",
                    message="이미 기록된 요청이에요. 다시 기록하지 않았어요.",
                    item=action.result.get("item"),
                    expense_id=action.result.get("expense_id"),
                )
            if action.status == "cancelled":
                raise ChatTokenConflict("취소된 요청이에요. 필요하면 다시 말씀해 주세요.")
            if datetime.now() > action.expires_at:
                action.status = "cancelled"
                self.svc.repo.add_pending(action)
                raise ChatTokenConflict("확인 시간이 지났어요. 다시 말씀해 주세요.")

            if action.kind == "command":
                done = self._run(ParsedCommand(**action.result["command"]), action.item_id or None, f"chat-{token}", confirmed=True)
                if done.status not in ("done", "info"):  # 그사이 목록이 바뀜
                    action.status = "cancelled"
                    self.svc.repo.add_pending(action)
                    raise ChatTokenConflict(done.message)
                item, message = (done.items[0] if done.items else None), done.message
            elif action.kind == "purchase":
                try:
                    expense, item, _ = self.svc.record_purchase(
                        action.item_id, action.quantity or 0, action.amount, None, request_id=f"chat-{token}"
                    )
                except ShoppingItemNotFound:
                    action.status = "cancelled"
                    self.svc.repo.add_pending(action)
                    raise ChatTokenConflict("그 사이에 항목이 삭제돼서 기록하지 않았어요.")
                if expense.amount is not None:
                    message = f"구매 완료로 기록하고 가계부에 {expense.amount:,}원을 반영했어요."
                else:
                    message = "구매 완료로 기록했어요. 실제 결제 금액을 입력하면 가계부에 반영할 수 있어요."
            else:
                try:
                    item = self.svc.get_item(action.item_id)
                    self.svc.delete_item(action.item_id)
                except ShoppingItemNotFound:
                    item = None
                message = "장보기에서 삭제했어요."

            action.status = "applied"
            expense_id = expense.id if action.kind == "purchase" else None
            action.result = {"item": item, "expense_id": expense_id,'_ownerUserId':owner,'_commonContext':common}
            self.svc.repo.add_pending(action)
            return ConfirmResult(status="applied", message=message, item=item, expense_id=expense_id)

    @transactional
    def cancel(self, token: str, *, common_context=None) -> ConfirmResult:
        with self.svc.repo.lock:
            action = self.svc.repo.get_pending(token,for_update=True)
            if action is None:
                raise ChatTokenNotFound(token)
            owner=action.result.get('_ownerUserId')
            if owner and owner!=str(current_user_id() or ''):
                raise ChatTokenConflict('이 확인 요청을 취소할 수 없어요.')
            if action.result.get('_commonContext') and action.result['_commonContext']!=common_context:
                raise ChatTokenConflict('이 요청은 원래 대화의 취소 버튼에서 처리해 주세요.')
            if action.status == "applied":
                raise ChatTokenConflict("이미 기록된 요청이에요. 구매 기록 취소는 장보기 화면의 '구매 기록'에서 해 주세요.")
            action.status = "cancelled"
            self.svc.repo.add_pending(action)
            return ConfirmResult(status="cancelled", message="취소했어요. 아무것도 바꾸지 않았어요.")


chat = ShoppingChat(service)
