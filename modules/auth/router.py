"""회원가입, 로그인, 로그아웃을 처리합니다."""

import base64
import hashlib
import logging
import os
import re
import secrets
import smtplib
import sqlite3
import time
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from modules.auth.local_recovery import send_mail, send_reset_email, smtp_configuration, valid_reset
from shared.account_db import account_db, nickname_key
from shared.account_session import (
    SESSION_COOKIE,
    SESSION_LIFETIME,
    current_user,
    digest_session,
    hash_password,
    password_matches,
    set_session_cookie,
    verify_browser_origin,
)

from shared.fridge_context import ACTIVE_FRIDGE_COOKIE
from shared.database import enabled as database_enabled
from shared.login_scope import ensure_fridge
from shared.supabase_account import (
    ACCESS_COOKIE, EMAIL_ALREADY_IN_USE, REFRESH_COOKIE, SupabaseConfig, SupabaseUser, call, clear_cookies,
    configuration, forget_user, set_cookies,
)

router = APIRouter(tags=["auth"])
api_router = APIRouter(prefix="/api/auth", dependencies=[Depends(verify_browser_origin)])
_CONFIRMATION_PATH = "/auth/confirmed"
_RECOVERY_PATH = "/auth/reset-password"
_RECOVERY_API = "/api/auth/recovery"
_RECOVERY_VERIFIER = "aimeal_recovery_verifier"
_RECOVERY_TOKEN = "aimeal_recovery_token"
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_NICKNAME_IN_USE = "이미 사용 중인 닉네임이에요."
_CONFIRMATION_AGE = 60 * 60
_CONFIRMATION_COOLDOWN = 60
_DUMMY_PASSWORD = "0" * 32 + ":" + "0" * 64


class RecoveryRequest(BaseModel):
    email: Annotated[str, Field(min_length=3, max_length=254)]


class RecoveryLink(BaseModel):
    code: Annotated[str | None, Field(min_length=1, max_length=512)] = None
    local_token: Annotated[str | None, Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")] = None


class NewPassword(BaseModel):
    password: Annotated[str, Field(min_length=8, max_length=128)]
    confirmation: Annotated[str, Field(max_length=128)]


class Withdrawal(BaseModel):
    password: Annotated[str, Field(min_length=1, max_length=128)]


class Credentials(RecoveryRequest):
    password: Annotated[str, Field(min_length=1, max_length=128)]


class NicknameCheck(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=40)]


class Registration(Credentials):
    name: Annotated[str, Field(min_length=1, max_length=40)]
    password: Annotated[str, Field(min_length=8, max_length=128)]
    confirmation: Annotated[str, Field(max_length=128)]


def normalized_email(email: str) -> str:
    email = email.strip().casefold()
    if not _EMAIL.fullmatch(email):
        raise HTTPException(422, "이메일 주소를 확인해 주세요.")
    return email


def _nickname_available(name: str, config: SupabaseConfig | None) -> bool:
    if config:
        return call(config, "/rest/v1/rpc/aimeal_nickname_available", method="POST",
                    body={"p_name": name}) is True
    with account_db() as db:
        return not db.execute(
            "SELECT 1 FROM account_users WHERE aimeal_nickname_key(name) = ?",
            (nickname_key(name),),
        ).fetchone()


@api_router.post("/nickname-check")
def check_nickname(data: NicknameCheck) -> dict[str, bool]:
    name = data.name.strip()
    if not name:
        raise HTTPException(422, "닉네임을 입력해 주세요.")
    return {"available": _nickname_available(name, configuration())}


def _send_signup_confirmation(mail_config, user_id: int, email: str, redirect: str) -> None:
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    digest = digest_session(token)
    with account_db() as db:
        db.execute("BEGIN IMMEDIATE")
        result = db.execute(
            """INSERT INTO account_email_confirmations (user_id, digest, expires_at)
               SELECT id, ?, ? FROM account_users WHERE id = ? AND email_verified = 0
               ON CONFLICT (user_id) DO UPDATE SET digest = excluded.digest, expires_at = excluded.expires_at
               WHERE account_email_confirmations.expires_at <= ?""",
            (digest, now + _CONFIRMATION_AGE, user_id, now + _CONFIRMATION_AGE - _CONFIRMATION_COOLDOWN),
        )
        if not result.rowcount:
            return
    link = redirect + "#" + urlencode({"access_token": token, "type": "signup"})
    try:
        send_mail(mail_config, email, "에이밀 가입 확인",
                  f"아래 링크를 열어 이메일을 확인해 주세요. 링크는 1시간 동안 유효합니다.\n\n{link}")
    except (OSError, smtplib.SMTPException):
        with account_db() as db:
            db.execute("DELETE FROM account_email_confirmations WHERE digest = ?", (digest,))
        raise HTTPException(503, "가입 확인 메일을 보내지 못했어요. 잠시 뒤 다시 로그인해 주세요.") from None


def _create_session(db: sqlite3.Connection, request: Request, user_id: int) -> str:
    now = int(time.time())
    db.execute("DELETE FROM account_sessions WHERE expires_at <= ?", (now,))
    if old_token := request.cookies.get(SESSION_COOKIE):
        db.execute("DELETE FROM account_sessions WHERE digest = ?", (digest_session(old_token),))
    token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO account_sessions (digest, user_id, expires_at) VALUES (?, ?, ?)",
        (digest_session(token), user_id, now + SESSION_LIFETIME),
    )
    return token


@api_router.get("/status", summary="회원가입·인증 모듈 연결 확인")
def module_status() -> dict[str, str]:
    return {"module": "auth", "status": "ok"}


@router.get(_RECOVERY_PATH, include_in_schema=False)
@router.get(_CONFIRMATION_PATH, include_in_schema=False)
def email_confirmation_page() -> FileResponse:
    return FileResponse(
        Path(__file__).resolve().parents[1] / "profile" / "account.html",
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@api_router.post("/confirm-email", status_code=204, include_in_schema=False)
def check_confirmed_email(authorization: Annotated[str, Header()] = "") -> None:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 8192:
        raise HTTPException(401, "유효한 가입 확인 링크가 필요해요.")
    config = configuration()
    if config:
        user = call(config, "/auth/v1/user", token=token)
        if not user.get("email_confirmed_at"):
            raise HTTPException(401, "이메일 확인을 완료하지 못했어요.")
        return
    with account_db() as db:
        db.execute("BEGIN IMMEDIATE")
        pending = db.execute(
            "DELETE FROM account_email_confirmations WHERE digest = ? AND expires_at > ? RETURNING user_id",
            (digest_session(token), int(time.time())),
        ).fetchone()
        if not pending:
            raise HTTPException(401, "유효한 가입 확인 링크가 필요해요.")
        user_id = pending["user_id"]
        db.execute("UPDATE account_users SET email_verified = 1 WHERE id = ?", (user_id,))
        db.execute("DELETE FROM account_sessions WHERE user_id = ?", (user_id,))


def email_redirect_url(path: str = _CONFIRMATION_PATH) -> str:
    url = os.getenv("SUPABASE_EMAIL_REDIRECT_URL", "").strip()
    if path == _RECOVERY_PATH:
        url = os.getenv("AIMEAL_PASSWORD_RESET_URL", "").strip()
        if not url:
            return urlunsplit(urlsplit(email_redirect_url())._replace(path=path))
    if not url:
        return "http://127.0.0.1:8000" + path
    try:
        parsed = urlsplit(url)
        local = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        port = parsed.port
    except ValueError:
        raise HTTPException(503, "가입 확인 페이지 주소 설정을 확인해 주세요.") from None
    if not (
        parsed.hostname and parsed.path == path
        and not (parsed.username or parsed.password or parsed.query or parsed.fragment)
        and (parsed.scheme == "https" or parsed.scheme == "http" and local)
        and port != 0 and not any(character.isspace() for character in url)
    ):
        raise HTTPException(503, "가입 확인 페이지 주소 설정을 확인해 주세요.")
    return url


logger = logging.getLogger(__name__)


def _recovery_cookie(request: Request, response: Response, key: str, value: str, age: int) -> None:
    response.set_cookie(
        key, value, path=_RECOVERY_API, max_age=age, httponly=True, samesite="lax",
        secure=request.url.scheme == "https" or os.getenv("AIMEAL_SECURE_COOKIE") == "1",
    )


@api_router.post("/recovery/request", status_code=202)
def request_recovery(data: RecoveryRequest, request: Request, response: Response) -> None:
    email = normalized_email(data.email)
    redirect = email_redirect_url(_RECOVERY_PATH)
    if config := configuration():
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        try:
            call(config, "/auth/v1/recover?" + urlencode({"redirect_to": redirect}), method="POST",
                 body={"email": email, "code_challenge": challenge, "code_challenge_method": "s256"})
        except HTTPException as error:
            logger.info("Password recovery rejected by Supabase (status %s)", error.status_code)
        _recovery_cookie(request, response, _RECOVERY_VERIFIER, verifier, 3600)
        return
    send_reset_email(email, redirect)


@api_router.post("/recovery/open", status_code=204)
def open_recovery(data: RecoveryLink, request: Request, response: Response) -> None:
    invalid = HTTPException(422, "재설정 링크가 만료되었거나 사용할 수 없어요. 새 메일을 요청해 주세요.")
    if config := configuration():
        verifier = request.cookies.get(_RECOVERY_VERIFIER)
        if not (data.code and verifier) or data.local_token:
            raise invalid
        try:
            session = call(config, "/auth/v1/token?grant_type=pkce", method="POST",
                           body={"auth_code": data.code, "code_verifier": verifier})
        except HTTPException as error:
            if error.status_code < 500:
                raise invalid from None
            raise
        token = session.get("access_token") if isinstance(session, dict) else None
        if not token:
            raise invalid
        response.delete_cookie(_RECOVERY_VERIFIER, path=_RECOVERY_API)
    else:
        if not data.local_token or data.code:
            raise invalid
        token = data.local_token
        with account_db() as db:
            if not valid_reset(db, token):
                raise invalid
    _recovery_cookie(request, response, _RECOVERY_TOKEN, token, 600)


@api_router.post("/recovery/complete", status_code=204)
def complete_recovery(data: NewPassword, request: Request, response: Response) -> None:
    if data.password != data.confirmation:
        raise HTTPException(422, "비밀번호가 일치하지 않아요.")
    token = request.cookies.get(_RECOVERY_TOKEN)
    if not token or len(token) > 8192:
        raise HTTPException(422, "재설정 링크를 다시 열어 주세요.")
    if config := configuration():
        try:
            call(config, "/auth/v1/user", method="PUT", body={"password": data.password}, token=token)
        except HTTPException as error:
            if error.status_code in (401, 403):
                raise HTTPException(422, "재설정 링크가 만료되었어요. 새 메일을 요청해 주세요.") from None
            raise
        try:
            call(config, "/auth/v1/logout?scope=global", method="POST", token=token)
        except HTTPException as error:
            logger.warning("Password changed but session revocation returned %s", error.status_code)
        clear_cookies(request, response)
    else:
        password_digest = hash_password(data.password)
        with account_db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not (reset := valid_reset(db, token)):
                raise HTTPException(422, "재설정 링크가 만료되었어요. 새 메일을 요청해 주세요.")
            user_id = reset["user_id"]
            db.execute("UPDATE account_users SET password_digest = ? WHERE id = ?", (password_digest, user_id))
            db.execute("DELETE FROM account_sessions WHERE user_id = ?", (user_id,))
            db.execute("DELETE FROM account_password_resets WHERE user_id = ?", (user_id,))
    response.delete_cookie(_RECOVERY_TOKEN, path=_RECOVERY_API)
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(ACTIVE_FRIDGE_COOKIE)


_OWNED_FRIDGE = "본인 소유 냉장고가 있어요. 냉장고를 먼저 정리한 뒤 다시 시도해 주세요."


@api_router.post("/withdraw", status_code=204)
def withdraw(
    data: Withdrawal, request: Request, response: Response,
    user: Annotated[int | SupabaseUser, Depends(current_user)],
) -> None:
    invalid_password = HTTPException(422, "현재 비밀번호를 확인해 주세요.")
    if isinstance(user, SupabaseUser):
        key = (os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
        if not key:
            raise HTTPException(503, "회원탈퇴 서버 설정을 확인해 주세요.")
        try:
            session = call(user.config, "/auth/v1/token?grant_type=password", method="POST",
                           body={"email": user.email, "password": data.password})
        except HTTPException as error:
            if error.status_code in (401, 403, 422):
                raise invalid_password from None
            raise
        if session.get("user", {}).get("id") != user.id:
            raise invalid_password
        admin = SupabaseConfig(user.config.url, key)
        result = call(admin, "/rest/v1/rpc/aimeal_withdraw_account", method="POST",
                      body={"p_user_id": user.id}, token=None if key.startswith("sb_secret_") else key)
        if result == "owns_fridge":
            raise HTTPException(409, _OWNED_FRIDGE)
        if result == "linked_data":
            raise HTTPException(409, "계정에 연결된 기록이 있어요. 기록을 확인한 뒤 다시 시도해 주세요.")
        if result not in ("deleted", "missing"):
            raise HTTPException(502, "회원탈퇴 결과를 확인하지 못했어요.")
        forget_user(user)
        clear_cookies(request, response)
    else:
        with account_db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT password_digest FROM account_users WHERE id = ?", (user,)).fetchone()
            if not row or not password_matches(data.password, row["password_digest"]):
                raise invalid_password
            if db.execute(
                "SELECT 1 FROM refrigerator_invitations WHERE owner_id = ? AND status = 'accepted'",
                (user,),
            ).fetchone():
                raise HTTPException(409, _OWNED_FRIDGE)
            db.execute("DELETE FROM account_users WHERE id = ?", (user,))
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(ACTIVE_FRIDGE_COOKIE)


@api_router.post("/signup", status_code=202)
def signup(data: Registration) -> dict:
    name = data.name.strip()
    email = normalized_email(data.email)
    if not name:
        raise HTTPException(422, "닉네임을 입력해 주세요.")
    if data.password != data.confirmation:
        raise HTTPException(422, "비밀번호가 일치하지 않아요.")
    redirect = email_redirect_url()
    if config := configuration():
        if not _nickname_available(name, config):
            raise HTTPException(409, _NICKNAME_IN_USE)
        settings = call(config, "/auth/v1/settings")
        if not isinstance(settings, dict) or settings.get("mailer_autoconfirm") is not False:
            raise HTTPException(503, "가입 이메일 인증 설정을 확인해 주세요.")
        signup_path = "/auth/v1/signup?" + urlencode({"redirect_to": redirect})
        try:
            session = call(config, signup_path, method="POST", body={
                "email": email, "password": data.password,
                "data": {"aimeal_signup": True, "display_name": name},
            })
        except HTTPException as error:
            if error.status_code == 409 and error.detail == EMAIL_ALREADY_IN_USE:
                # Match the response Supabase uses when it conceals an existing account.
                return {"email_confirmation_required": True}
            if error.status_code == 503 and not _nickname_available(name, config):
                raise HTTPException(409, _NICKNAME_IN_USE) from None
            raise
        if not isinstance(session, dict) or session.get("access_token"):
            raise HTTPException(503, "가입 이메일 인증 설정을 확인해 주세요.")
        return {"email_confirmation_required": True}

    if not _nickname_available(name, None):
        raise HTTPException(409, _NICKNAME_IN_USE)
    mail_config = smtp_configuration()
    password_digest = hash_password(data.password)
    try:
        with account_db() as db:
            db.execute("BEGIN IMMEDIATE")
            legacy = any(row["name"] == "username" for row in db.execute("PRAGMA table_info(account_users)"))
            if legacy:
                user = db.execute(
                    "INSERT INTO account_users (username, name, email, password_digest) VALUES (?, ?, ?, ?) RETURNING id",
                    (secrets.token_hex(14), name, email, password_digest),
                ).fetchone()
            else:
                user = db.execute(
                    "INSERT INTO account_users (name, email, password_digest) VALUES (?, ?, ?) RETURNING id",
                    (name, email, password_digest),
                ).fetchone()
    except sqlite3.IntegrityError as error:
        if str(error) == "UNIQUE constraint failed: account_users.email":
            return {"email_confirmation_required": True}
        if str(error) == "aimeal_nickname_in_use":
            raise HTTPException(409, _NICKNAME_IN_USE) from None
        raise
    _send_signup_confirmation(mail_config, user["id"], email, redirect)
    return {"email_confirmation_required": True}


@api_router.post("/login")
def login(data: Credentials, request: Request, response: Response) -> dict:
    email = normalized_email(data.email)
    if config := configuration():
        session = call(config, "/auth/v1/token?grant_type=password", method="POST",
                       body={"email": email, "password": data.password})
        user = session["user"]
        if not user.get("email_confirmed_at"):
            raise HTTPException(403, "이메일 확인을 완료한 뒤 로그인해 주세요.")
        set_cookies(request, response, session)
        response.delete_cookie(ACTIVE_FRIDGE_COOKIE)
        if database_enabled():
            try:  # 첫 로그인이면 "OOO의 냉장고"를 만들어 홈·장보기·가계부를 바로 쓸 수 있게
                ensure_fridge(user["id"])
            except Exception:
                logger.exception("첫 냉장고를 만들지 못했어요 (장보기·가계부를 열 때 다시 시도)")
        return {"name": (user.get("user_metadata") or {}).get("display_name"), "user_id": user["id"]}
    with account_db() as db:
        db.execute("BEGIN IMMEDIATE")
        user = db.execute(
            "SELECT id, name, password_digest, email_verified FROM account_users WHERE email = ?", (email,),
        ).fetchone()
        matched = password_matches(data.password, user["password_digest"] if user else _DUMMY_PASSWORD)
        if not user or not matched:
            raise HTTPException(401, "이메일 또는 비밀번호를 확인해 주세요.")
        token = _create_session(db, request, user["id"]) if user["email_verified"] else None
    if token is None:
        _send_signup_confirmation(smtp_configuration(), user["id"], email, email_redirect_url())
        raise HTTPException(403, "이메일 확인이 필요해요. 받은 가입 확인 메일에서 확인 링크를 눌러 주세요.")
    set_session_cookie(request, response, token)
    return {"name": user["name"]}


@api_router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> None:
    response.delete_cookie(ACTIVE_FRIDGE_COOKIE)
    if config := configuration():
        clear_cookies(request, response)
        access = request.cookies.get(ACCESS_COOKIE)
        refresh = request.cookies.get(REFRESH_COOKIE)
        try:
            if access:
                try:
                    call(config, "/auth/v1/logout?scope=local", method="POST", token=access)
                    return
                except HTTPException as error:
                    if error.status_code not in (401, 403):
                        raise
            if refresh:
                session = call(config, "/auth/v1/token?grant_type=refresh_token",
                               method="POST", body={"refresh_token": refresh})
                call(config, "/auth/v1/logout?scope=local", method="POST", token=session["access_token"])
        except HTTPException as error:
            if error.status_code not in (401, 403):
                response.status_code = 503
        return
    if token := request.cookies.get(SESSION_COOKIE):
        with account_db() as db:
            db.execute("DELETE FROM account_sessions WHERE digest = ?", (digest_session(token),))
    response.delete_cookie(SESSION_COOKIE)


router.include_router(api_router)
