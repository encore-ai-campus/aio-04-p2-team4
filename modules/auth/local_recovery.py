"""Password recovery for standalone SQLite installations with an SMTP relay."""

from email.message import EmailMessage
import logging
import os
import secrets
import smtplib
import sqlite3
import ssl
import time
from urllib.parse import urlencode

from fastapi import HTTPException

from shared.account_db import account_db
from shared.account_session import digest_session

_EXPIRY = 30 * 60
_RESEND_DELAY = 60
logger = logging.getLogger(__name__)


def smtp_configuration() -> tuple[str, int, str, str | None, str | None]:
    host = os.getenv("AIMEAL_SMTP_HOST", "").strip()
    sender = os.getenv("AIMEAL_SMTP_FROM", "").strip()
    if not host or not sender:
        raise HTTPException(503, "이메일 발송 설정을 확인해 주세요.")
    user = os.getenv("AIMEAL_SMTP_USERNAME")
    password = os.getenv("AIMEAL_SMTP_PASSWORD")
    try:
        port = int(os.getenv("AIMEAL_SMTP_PORT", "587"))
    except ValueError:
        raise HTTPException(503, "이메일 발송 설정을 확인해 주세요.") from None

    return host, port, sender, user, password


def send_mail(config, email: str, subject: str, body: str) -> None:
    host, port, sender, user, password = config
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, email, subject
    message.set_content(body)
    with smtplib.SMTP(host, port, timeout=6) as smtp:
        if host not in {"127.0.0.1", "localhost", "::1"} or user:
            smtp.starttls(context=ssl.create_default_context())
        if user:
            smtp.login(user, password or "")
        smtp.send_message(message)


def send_reset_email(email: str, redirect: str) -> None:
    mail_config = smtp_configuration()
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    digest = digest_session(token)
    with account_db() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM account_password_resets WHERE expires_at <= ?", (now,))
        row = db.execute("SELECT id FROM account_users WHERE email = ? AND email_verified = 1", (email,)).fetchone()
        if not row:
            return
        result = db.execute(
            """INSERT INTO account_password_resets (user_id, digest, expires_at, requested_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT (user_id) DO UPDATE SET
                   digest = excluded.digest, expires_at = excluded.expires_at,
                   requested_at = excluded.requested_at
               WHERE account_password_resets.requested_at <= ?""",
            (row["id"], digest, now + _EXPIRY, now, now - _RESEND_DELAY),
        )
        if not result.rowcount:
            return

    link = redirect + "#" + urlencode({"local_token": token})
    try:
        send_mail(mail_config, email, "에이밀 비밀번호 재설정",
                  f"아래 링크를 열어 에이밀 비밀번호를 재설정해 주세요. 링크는 30분 동안 유효합니다.\n\n{link}")
    except (OSError, smtplib.SMTPException) as error:
        logger.warning("Password reset email failed (%s)", type(error).__name__)
        with account_db() as db:
            db.execute("DELETE FROM account_password_resets WHERE digest = ?", (digest,))
        # Keep the same response as for a nonexistent email.
        return


def valid_reset(db: sqlite3.Connection, token: str):
    return db.execute(
        "SELECT user_id FROM account_password_resets WHERE digest = ? AND expires_at > ?",
        (digest_session(token), int(time.time())),
    ).fetchone()
