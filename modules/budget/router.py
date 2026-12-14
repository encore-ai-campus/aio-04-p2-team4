"""식비 가계부: 월 예산, 지출(거래) 기록, 남은 식비 계산.

화면: S-19 식비 가계부, S-38 예산 저장 완료
"""
from pathlib import Path
from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status, Depends, Request

from shared.login_scope import login_scope, page_or_login
from fastapi.responses import FileResponse

from .schemas import MONTH_PATTERN, BudgetSummary, BudgetUpdate, Expense, ExpenseCreate, ExpenseKind, ExpenseList, ExpenseUpdate, Member
from .service import ExpenseError, ExpenseNotFound, current_month, service
from .reporting import SpendingReport, build_report
from shared import llm

from .agent import AgentRequest, AgentResponse, handle as agent_handle, confirm as agent_confirm
from modules.agent.entrypoints import budget_report_request,budget_message_request

# 로그인한 사람의 냉장고로 한정 (화면 주소 /page는 page_or_login이 처리)
router = APIRouter(prefix="/api/budget", tags=["budget"], dependencies=[Depends(login_scope)])
STATIC_DIR = Path(__file__).parent / "static"
NO_CACHE = {"Cache-Control": "no-cache"}  # 화면 파일을 고치면 바로 반영되도록
STATIC_FILES = {"budget.js": "text/javascript", "budget.css": "text/css"}

MonthQuery = Query(None, pattern=MONTH_PATTERN, description="조회할 월(YYYY-MM). 비우면 이번 달(서버 현지 날짜 기준)")


def _not_found(expense_id: int) -> HTTPException:
    return HTTPException(status_code=404, detail=f"지출 {expense_id}을(를) 찾을 수 없습니다.")


@router.get("/status", summary="가계부 모듈 연결 확인")
def module_status() -> dict[str, str]:
    return {"module": "budget", "status": "ok", "assistant": "llm" if llm.enabled() else "rule"}


@router.get("/report", response_model=SpendingReport, summary="일·주·월 소비 리포트")
def spending_report(period: Literal["day", "week", "month"] = "month", anchor: date | None = None) -> SpendingReport:
    return budget_report_request(period,anchor,build_report)


@router.post("/agent/message", response_model=AgentResponse, summary="가계부 자연어 조회·기록 초안")
def agent_message(data: AgentRequest) -> AgentResponse:
    try:
        read_result=budget_message_request(data)
        return read_result if read_result is not None else agent_handle(data.text, data.history)
    except (ExpenseNotFound, ExpenseError, ValueError):
        return AgentResponse(status="clarify", message="거래를 찾거나 날짜를 해석하지 못했어요. 내용을 다시 확인해 주세요.")


@router.post("/agent/confirm/{token}", response_model=AgentResponse, summary="가계부 초안 확인 후 실행")
def agent_confirm_action(token: str) -> AgentResponse:
    try:
        return agent_confirm(token)
    except (ExpenseNotFound, ExpenseError, ValueError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


# ---- 예산 / 요약 ----


@router.get("/summary", response_model=BudgetSummary, summary="식비 가계부 요약")
def get_summary(month: str | None = MonthQuery) -> BudgetSummary:
    """금액이 입력된 거래만 지출에 더합니다. 예산을 저장하지 않은 달은 기본 400,000원입니다."""
    return service.summary(month or current_month())


@router.put("/monthly", response_model=BudgetSummary, summary="월 예산 저장")
def set_budget(data: BudgetUpdate, month: str | None = MonthQuery) -> BudgetSummary:
    return service.set_budget(month or current_month(), data.amount)


# ---- 지출 ----


@router.get("/expenses", response_model=ExpenseList, summary="지출(거래) 목록")
def list_expenses(month: str | None = MonthQuery, include_cancelled: bool = False) -> ExpenseList:
    return service.list_expenses(month or current_month(), include_cancelled)


@router.get("/members", response_model=list[Member], summary="같은 냉장고를 쓰는 사람 (로그인 전에는 빈 목록)")
def list_members() -> list[Member]:
    return service.members()


@router.post("/expenses", response_model=Expense, status_code=status.HTTP_201_CREATED, summary="지출 직접 기록")
def add_expense(data: ExpenseCreate) -> Expense:
    try:
        return service.add_manual(data)
    except ExpenseError as error:
        raise HTTPException(status_code=422, detail=str(error))


@router.get("/expenses/{expense_id}", response_model=Expense, summary="지출 조회")
def get_expense(expense_id: int) -> Expense:
    try:
        return service.get_expense(expense_id)
    except ExpenseNotFound:
        raise _not_found(expense_id)


@router.patch("/expenses/{expense_id}", response_model=Expense, summary="지출 수정 (금액 입력·수정)")
def update_expense(expense_id: int, data: ExpenseUpdate) -> Expense:
    """같은 거래의 금액을 바꾸므로 여러 번 수정해도 중복 합산되지 않습니다."""
    try:
        return service.update_expense(expense_id, data)
    except ExpenseNotFound:
        raise _not_found(expense_id)
    except ExpenseError as error:
        raise HTTPException(status_code=422, detail=str(error))


@router.post("/expenses/{expense_id}/cancel", response_model=Expense, summary="지출 취소")
def cancel_expense(expense_id: int) -> Expense:
    """취소한 거래는 합계에서 빠집니다. 장보기 구매면 구매 완료 수량도 되돌립니다. 두 번 눌러도 한 번만 처리합니다."""
    try:
        expense = service.get_expense(expense_id)
    except ExpenseNotFound:
        raise _not_found(expense_id)
    try:
        if expense.kind is ExpenseKind.shopping:
            from modules.shopping.service import ShoppingError
            from modules.shopping.service import service as shopping_service  # 순환 import 방지

            try:
                return shopping_service.cancel_purchase(expense_id)[0]
            except ShoppingError as error:
                raise HTTPException(status_code=409, detail=str(error))
        return service.cancel_expense(expense_id)[0]
    except ExpenseError as error:
        raise HTTPException(status_code=409, detail=str(error))


# ---- 화면 ----


@router.get("/page", include_in_schema=False)
def page(request: Request):
    return page_or_login(request, lambda: FileResponse(STATIC_DIR / "budget.html", media_type="text/html", headers=NO_CACHE))


@router.get("/page/{filename}", include_in_schema=False)
def page_asset(filename: str) -> FileResponse:
    if filename not in STATIC_FILES:  # 정해진 파일만 제공 (경로 조작 방지)
        raise HTTPException(status_code=404)
    return FileResponse(STATIC_DIR / filename, media_type=STATIC_FILES[filename], headers=NO_CACHE)
