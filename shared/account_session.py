"""Password verification and the authenticated-user dependency."""

import hashlib
import hmac
import os
import secrets
import time

from fastapi import HTTPException, Request, Response

from shared.account_db import account_db
from shared.supabase_account import SupabaseUser, authenticated_user, configuration

SESSION_COOKIE = "aimeal_account"
SESSION_LIFETIME = 7 * 24 * 60 * 60
_PASSWORD_ROUNDS = 600_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    return f"{salt}:{_password_digest(password, salt)}"


def _password_digest(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), _PASSWORD_ROUNDS
    ).hex()


def password_matches(password: str, saved: str) -> bool:
    salt, expected = saved.split(":", 1)
    return hmac.compare_digest(_password_digest(password, salt), expected)


def digest_session(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def verify_browser_origin(request: Request) -> None:
    site = request.headers.get("sec-fetch-site")
    if site not in (None, "same-origin", "none"):
        raise HTTPException(403, "같은 사이트에서 다시 시도해 주세요.")
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(403, "같은 사이트에서 다시 시도해 주세요.")


def set_session_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_LIFETIME, httponly=True,
        secure=request.url.scheme == "https" or os.getenv("AIMEAL_SECURE_COOKIE") == "1",
        samesite="lax",
    )


def current_user(request: Request, response: Response) -> int | SupabaseUser:
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        verify_browser_origin(request)
    if config := configuration():
        return authenticated_user(request, response, config)
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with account_db() as db:
            session = db.execute(
                """SELECT s.user_id FROM account_sessions s JOIN account_users u ON u.id = s.user_id
                       WHERE s.digest = ? AND s.expires_at > ? AND u.email_verified = 1""",
                (digest_session(token), int(time.time())),
            ).fetchone()
        if session:
            return session["user_id"]
    raise HTTPException(401, "로그인이 필요해요.")
