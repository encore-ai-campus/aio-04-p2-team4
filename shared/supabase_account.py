"""Server-side Supabase Auth and Data API transport."""

import hashlib
import json
import os
from time import monotonic
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import UUID

from fastapi import HTTPException, Request as BrowserRequest, Response

ACCESS_COOKIE = "aimeal_sb_access"
REFRESH_COOKIE = "aimeal_sb_refresh"
REFRESH_COOKIE_AGE = 30 * 86_400
EMAIL_ALREADY_IN_USE = "이미 사용 중인 이메일이에요."


class SessionExpired(HTTPException):
    """Invalid browser credentials; the app clears cookies in its response handler."""

    def __init__(self):
        super().__init__(401, "로그인이 만료되었어요. 다시 로그인해 주세요.")


@dataclass(frozen=True)
class SupabaseConfig:
    url: str
    public_key: str


def configuration() -> SupabaseConfig | None:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    public = (os.getenv("SUPABASE_PUBLISHABLE_KEY") or os.getenv("SUPABASE_ANON_KEY") or "").strip()
    if not (url or public):
        return None
    origin = urlsplit(url)
    local = origin.hostname in ("127.0.0.1", "localhost", "::1")
    if not (
        public and origin.hostname and not origin.username and not origin.password
        and not origin.path and not origin.query and not origin.fragment
        and (origin.scheme == "https" or local and origin.scheme == "http")
    ):
        raise HTTPException(503, "Supabase 연결 설정을 확인해 주세요.")
    if public.startswith("sb_secret_"):
        raise HTTPException(503, "Supabase 공개 키 설정을 확인해 주세요.")
    return SupabaseConfig(url, public)


def call(
    config: SupabaseConfig, path: str, *, method: str = "GET",
    body: dict | None = None, token: str | None = None,
):
    headers = {"apikey": config.public_key, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = Request(config.url + path, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=8) as response:
            result = response.read()
        return json.loads(result) if result else None
    except HTTPError as error:
        try:
            payload = json.loads(error.read())
        except (ValueError, UnicodeError):
            payload = {}
        code = payload.get("error_code") or payload.get("code")
        if path in ("/auth/v1/user", "/auth/v1/token?grant_type=refresh_token") and code in {
            "refresh_token_not_found", "refresh_token_already_used", "session_not_found",
            "user_not_found", "bad_jwt", "jwt_expired", "invalid_grant", "invalid_refresh_token",
        }:
            raise HTTPException(401, "로그인이 만료되었어요. 다시 로그인해 주세요.") from None
        if code == "email_not_confirmed":
            raise HTTPException(403, "이메일 확인을 완료한 뒤 로그인해 주세요.") from None
        if code == "email_address_not_authorized":
            raise HTTPException(422, "이 주소로 가입 확인 메일을 보낼 수 없어요.") from None
        if code == "23505" and payload.get("message") == "AImeal nickname already in use":
            raise HTTPException(409, "이미 사용 중인 닉네임이에요.") from None
        if code in {"email_exists", "user_already_exists", "23505"}:
            message = ("이미 구성원이거나 초대 대기 중이에요."
                       if path.startswith("/rest/v1/rpc/aimeal_inv") else EMAIL_ALREADY_IN_USE)
            raise HTTPException(409, message) from None
        if path == "/auth/v1/token?grant_type=pkce" and 400 <= error.code < 500 and error.code != 429:
            raise HTTPException(422, "재설정 링크를 확인해 주세요.") from None
        if code == "P0002":
            raise HTTPException(404, "대상을 찾을 수 없어요.") from None
        if code == "22023" or code == "weak_password":
            raise HTTPException(422, "입력한 내용을 확인해 주세요.") from None
        if error.code == 429:
            raise HTTPException(429, "잠시 후 다시 시도해 주세요.") from None
        if error.code in (400, 401, 422) and path == "/auth/v1/token?grant_type=password":
            raise HTTPException(401, "이메일 또는 비밀번호를 확인해 주세요.") from None
        if error.code in (401, 403):
            raise HTTPException(error.code, "로그인 상태를 확인해 주세요.") from None
        raise HTTPException(503, "Supabase 요청을 완료하지 못했어요.") from None
    except (URLError, TimeoutError, ValueError):
        raise HTTPException(503, "Supabase 요청을 완료하지 못했어요.") from None


@dataclass(frozen=True)
class SupabaseUser:
    id: str
    email: str
    access_token: str
    config: SupabaseConfig

    def rpc(self, name: str, **data):
        return call(self.config, "/rest/v1/rpc/" + name, method="POST", body=data, token=self.access_token)


def _secure(request: BrowserRequest) -> bool:
    return request.url.scheme == "https" or os.getenv("AIMEAL_SECURE_COOKIE") == "1"


def set_cookies(request: BrowserRequest, response: Response, session: dict) -> None:
    access, refresh = session.get("access_token"), session.get("refresh_token")
    if not isinstance(access, str) or not isinstance(refresh, str) or not access or not refresh:
        raise HTTPException(502, "Supabase 세션을 확인하지 못했어요.")
    options = dict(httponly=True, secure=_secure(request), samesite="lax")
    response.set_cookie(ACCESS_COOKIE, access, max_age=int(session.get("expires_in", 3600)), **options)
    response.set_cookie(REFRESH_COOKIE, refresh, max_age=REFRESH_COOKIE_AGE, **options)


def clear_cookies(request: BrowserRequest, response: Response) -> None:
    for cookie in (ACCESS_COOKIE, REFRESH_COOKIE):
        response.delete_cookie(cookie, httponly=True, secure=_secure(request), samesite="lax")


def authenticated_user(request: BrowserRequest, response: Response, config: SupabaseConfig) -> SupabaseUser:
    access = request.cookies.get(ACCESS_COOKIE)
    if access:
        try:
            return get_user(config, access)
        except HTTPException as error:
            if error.status_code not in (401, 403):
                raise
            _user_memory.pop(hashlib.sha256(access.encode()).hexdigest(), None)
    if refresh := request.cookies.get(REFRESH_COOKIE):
        try:
            session = call(config, "/auth/v1/token?grant_type=refresh_token",
                           method="POST", body={"refresh_token": refresh})
            if not isinstance(session, dict) or not isinstance(session.get("access_token"), str):
                raise HTTPException(502, "Supabase 세션을 확인하지 못했어요.")
            user = get_user(config, session["access_token"])
        except HTTPException as error:
            if error.status_code in (401, 403):
                raise SessionExpired() from None
            raise
        set_cookies(request, response, session)
        return user
    raise SessionExpired()


# 같은 로그인 열쇠(access token)는 1분 동안 Supabase에 다시 묻지 않는다 (요청마다 약 0.5초 절약).
# access token은 로그아웃해도 만료 시각까지 유효한 값이라, 잠깐 기억해도 보안 수준은 같다.
_USER_MEMORY_SECONDS = 60
_user_memory: dict[str, tuple[SupabaseUser, float]] = {}


def get_user(config: SupabaseConfig, access: str) -> SupabaseUser:
    key = hashlib.sha256(access.encode()).hexdigest()
    remembered = _user_memory.get(key)
    if remembered and remembered[1] > monotonic() and remembered[0].config == config:
        return remembered[0]
    user = _fetch_user(config, access)
    if len(_user_memory) > 1000:
        _user_memory.clear()
    _user_memory[key] = (user, monotonic() + _USER_MEMORY_SECONDS)
    return user


def forget_user(user: SupabaseUser) -> None:
    for key, (cached_user, _) in tuple(_user_memory.items()):
        if cached_user.id == user.id and cached_user.config == user.config:
            _user_memory.pop(key, None)


def _fetch_user(config: SupabaseConfig, access: str) -> SupabaseUser:
    user = call(config, "/auth/v1/user", token=access)
    if not isinstance(user, dict) or not user.get("email_confirmed_at"):
        raise HTTPException(403, "이메일 확인을 완료한 뒤 로그인해 주세요.")
    try:
        return SupabaseUser(str(UUID(user["id"])), user["email"], access, config)
    except (KeyError, TypeError, ValueError):
        raise HTTPException(502, "Supabase 계정을 확인하지 못했어요.") from None
