"""LLM 연결 (장보기·가계부 도우미, 영수증 공용).

LLM은 문장을 읽고 '어떤 기능을 어떤 값으로 쓸지'만 고릅니다. 저장·계산·조회는 각 모듈의 코드가 합니다.
모두 OpenAI 호환 API로 부릅니다. 설정은 .env에만 두고 브라우저로 보내지 않습니다.

    LLM_PROVIDER=gemini,groq   앞에서부터 사용. 한도 초과·오류면 다음 서비스로 넘어감.
                               비우면 LLM을 쓰지 않고 규칙 기반으로 동작
    GEMINI_API_KEY=...         키가 없는 서비스는 건너뜀
    GROQ_API_KEY=...
    LLM_PROVIDER=openai        OpenAI 키 하나로 전체(장보기·가계부·영수증·홈 채팅·사진)를 돌릴 때
    OPENAI_API_KEY=...
    OPENAI_LLM_MODEL=...       비우면 gpt-4.1-mini
"""
import json
import logging
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Any, Callable, TypeVar

from pydantic import BaseModel, Field

logger = logging.getLogger("aimeal.llm")


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    model: str
    key_name: str


PROVIDERS = {p.name: p for p in (
    # gemini-2.5-flash는 2026-12-01 종료. 대체 모델이 3.5-flash-lite
    Provider("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.5-flash-lite", "GEMINI_API_KEY"),
    Provider("groq", "https://api.groq.com/openai/v1", "openai/gpt-oss-120b", "GROQ_API_KEY"),
    Provider("openai", "https://api.openai.com/v1", "gpt-4.1-mini", "OPENAI_API_KEY"),
)}
_REASONING_PREFIXES = ("gpt-5", "o1", "o3", "o4")  # OpenAI 추론 모델: temperature 0을 받지 않음


def model_of(chosen: Provider) -> str:
    if chosen.name == "openai":
        return setting("OPENAI_LLM_MODEL") or chosen.model
    return chosen.model


def _tuning(chosen: Provider, model: str, exact: bool) -> dict[str, Any]:
    """서비스·모델마다 받는 설정이 달라서 맞춰 보냄. exact=True면 답을 흔들리지 않게(temperature 0)"""
    if chosen.name == "openai":
        if model.startswith(_REASONING_PREFIXES):
            return {"reasoning_effort": "low"}
        return {"temperature": 0} if exact else {}
    return {"temperature": 0, "reasoning_effort": "low"} if exact else {"reasoning_effort": "low"}
TIMEOUT_SECONDS = 6
_resume_at: dict[str, float] = {}  # 서비스별로, 한도 초과·연결 실패 뒤 다시 부를 시각. 매번 기다리지 않게 함
T = TypeVar("T")


class LLMUnavailable(Exception):
    """LLM을 쓸 수 없거나 답이 올바르지 않음. 부른 쪽은 규칙 기반으로 처리합니다."""


class Turn(BaseModel):
    """앞서 나눈 대화 한 줄. 화면이 최근 몇 줄만 보내고 서버에는 저장하지 않습니다."""

    role: str = Field(pattern="^(user|assistant)$")
    text: str = Field(min_length=1, max_length=500)


def setting(name: str) -> str | None:
    if name in os.environ:
        return os.environ[name].strip() or None
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == name:
            return value.strip().strip('"').strip("'") or None
    return None


def providers(setting_name: str = "LLM_PROVIDER") -> list[Provider]:
    """쓸 수 있는 서비스를 쓰는 순서대로"""
    names = [name.strip().lower() for name in (setting(setting_name) or "").split(",")]
    return [PROVIDERS[name] for name in dict.fromkeys(names) if name in PROVIDERS and setting(PROVIDERS[name].key_name)]


RECEIPT_SETTING = "RECEIPT_LLM_PROVIDER"  # 영수증·사진 인식만 따로 (예: gemini,openai). 비우면 LLM_PROVIDER


def receipt_providers() -> list[Provider]:
    """영수증 사진 읽기·사진 종류 구분에 쓰는 서비스 순서. 레시피는 이 설정과 상관없이 OpenAI"""
    return providers(RECEIPT_SETTING) or providers()


def enabled() -> bool:
    return bool(providers())


def tool(name: str, description: str, properties: dict[str, Any] | None = None) -> dict[str, Any]:
    """모든 값은 비울 수 있음(null). 말하지 않은 값을 지어내지 않게 하려는 것"""
    properties = properties or {}
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False},
    }}


def _post(chosen: Provider, body: dict[str, Any], timeout: float = TIMEOUT_SECONDS) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{chosen.base_url}/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {setting(chosen.key_name)}", "Content-Type": "application/json", "User-Agent": "aimeal/0.1"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _call(chosen: Provider, body: dict[str, Any], timeout: float = TIMEOUT_SECONDS) -> dict[str, Any]:
    """서비스 하나를 부르고 답 메시지를 돌려줌. 기록에는 문장과 키를 남기지 않음"""
    if monotonic() < _resume_at.get(chosen.name, 0):
        raise LLMUnavailable("paused")
    # reasoning_effort: 짧은 해석이라 오래 생각하지 않게 함
    model = model_of(chosen)
    body = {"model": model, **_tuning(chosen, model, exact=True), **body}
    try:
        # 기본 시간이면 예전처럼 두 값만 넘김 (테스트의 가짜 _post와 호환)
        reply = _post(chosen, body) if timeout == TIMEOUT_SECONDS else _post(chosen, body, timeout)
        return reply["choices"][0]["message"]
    except urllib.error.HTTPError as error:
        logger.warning("LLM 응답 오류 %s %s", chosen.name, error.code)
        if error.code == 429:
            try:
                wait = float(error.headers.get("retry-after") or 20)
            except ValueError:
                wait = 20
            _resume_at[chosen.name] = monotonic() + min(max(wait, 1), 60)
        elif error.code != 400:  # 400은 이 문장만의 문제일 수 있음
            _resume_at[chosen.name] = monotonic() + 30
        raise LLMUnavailable(str(error.code)) from error
    except (KeyError, IndexError, TypeError) as error:
        raise LLMUnavailable("empty answer") from error
    except (OSError, ValueError) as error:
        logger.warning("LLM 연결 실패 %s %s", chosen.name, type(error).__name__)
        _resume_at[chosen.name] = monotonic() + 30
        raise LLMUnavailable("connection") from error


VISION_PROVIDERS = {"gemini", "openai"}  # Groq의 gpt-oss는 사진을 읽지 못함


def _pause(chosen: Provider, error: Exception) -> None:
    if isinstance(error, urllib.error.HTTPError) and error.code == 429:
        try:
            wait = float(error.headers.get("retry-after") or 20)
        except ValueError:
            wait = 20
        _resume_at[chosen.name] = monotonic() + min(max(wait, 1), 60)
    elif not (isinstance(error, urllib.error.HTTPError) and error.code == 400):
        _resume_at[chosen.name] = monotonic() + 30


def open_chat(payload: dict[str, Any], timeout: float, vision: bool = False, purpose: str | None = None):
    """홈 AI(냉장고 대화·사진 인식)용: OpenAI 형식 요청을 LLM_PROVIDER 순서(Gemini→Groq)로 보낸다.

    열린 응답(스트리밍이면 SSE 그대로)과 서비스 이름을 돌려준다. 모두 실패하면 마지막 오류를 그대로 올린다
    (부른 쪽의 HTTPError·OSError 처리를 그대로 쓰기 위해). 레시피는 이 함수가 아니라 OpenAI를 쓴다.
    """
    body = {key: value for key, value in payload.items() if key not in ("store", "max_completion_tokens", "model")}
    if "max_completion_tokens" in payload:
        body["max_tokens"] = payload["max_completion_tokens"]
    failed: Exception = OSError("LLM_PROVIDER 또는 API 키가 설정되지 않았어요.")
    for chosen in (receipt_providers() if purpose == "receipt" else providers()):
        if vision and chosen.name not in VISION_PROVIDERS:
            continue
        if monotonic() < _resume_at.get(chosen.name, 0):
            continue
        request = urllib.request.Request(
            f"{chosen.base_url}/chat/completions",
            data=json.dumps(_chat_body(chosen, body), ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {setting(chosen.key_name)}", "Content-Type": "application/json", "User-Agent": "aimeal/0.1"},
        )
        try:
            return urllib.request.urlopen(request, timeout=timeout), chosen.name
        except (urllib.error.HTTPError, OSError) as error:
            logger.warning("홈 AI 연결 실패 %s %s", chosen.name, getattr(error, "code", type(error).__name__))
            _pause(chosen, error)
            failed = error
    raise failed


def _chat_body(chosen: Provider, body: dict[str, Any]) -> dict[str, Any]:
    model = model_of(chosen)
    body = {"model": model, **_tuning(chosen, model, exact=False), **body}
    if chosen.name == "openai" and "max_tokens" in body:  # OpenAI 최신 모델은 이 이름만 받음
        body["max_completion_tokens"] = body.pop("max_tokens")
    return body


def vision_enabled(purpose: str | None = None) -> bool:
    chosen = receipt_providers() if purpose == "receipt" else providers()
    return any(p.name in VISION_PROVIDERS for p in chosen)


def vision_json(system: str, text: str, image_url: str, timeout: float = 40) -> tuple[dict[str, Any], str]:
    """영수증 사진을 이미지 AI가 직접 읽어 JSON 하나로 받음 (RECEIPT_LLM_PROVIDER 순서, 실패하면 다음 서비스).
    (답, 서비스 이름). 모두 실패하면 LLMUnavailable. 기록에는 사진·문장·키를 남기지 않음"""
    failed = LLMUnavailable("off")
    for chosen in receipt_providers():
        if chosen.name not in VISION_PROVIDERS or monotonic() < _resume_at.get(chosen.name, 0):
            continue
        body = _chat_body(chosen, {"messages": [{"role": "system", "content": system}, {"role": "user", "content": [
            {"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": image_url}}]}],
            "response_format": {"type": "json_object"}, "max_tokens": 4000})
        try:
            message = _post(chosen, body, timeout)["choices"][0]["message"]
            data = json.loads(message["content"])
            if not isinstance(data, dict):
                raise ValueError("not an object")
            return data, chosen.name
        except urllib.error.HTTPError as error:
            logger.warning("영수증 이미지 AI 응답 오류 %s %s", chosen.name, error.code)
            _pause(chosen, error)
            failed = LLMUnavailable(str(error.code))
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            logger.warning("영수증 이미지 AI 실패 %s %s", chosen.name, type(error).__name__)
            if isinstance(error, OSError):
                _pause(chosen, error)
            failed = LLMUnavailable(type(error).__name__)
    raise failed


def _ask(body: dict[str, Any], read: Callable[[dict[str, Any]], T], timeout: float = TIMEOUT_SECONDS,
         purpose: str | None = None) -> T:
    """앞 서비스가 실패하거나 답이 올바르지 않으면 다음 서비스로. purpose='receipt'면 영수증 설정 순서"""
    failed = LLMUnavailable("off")
    for chosen in (receipt_providers() if purpose == "receipt" else providers()):
        try:
            return read(_call(chosen, body, timeout))
        except LLMUnavailable as error:
            failed = error
    raise failed


def ask_json(system: str, text: str, schema: dict[str, Any], timeout: float = TIMEOUT_SECONDS,
             purpose: str | None = None) -> dict[str, Any]:
    """schema에 맞는 JSON 하나를 받습니다. 영수증처럼 답이 긴 경우 timeout을 늘려 부릅니다."""
    def read(message: dict[str, Any]) -> dict[str, Any]:
        try:
            data = json.loads(message["content"])
        except (KeyError, TypeError, ValueError) as error:
            raise LLMUnavailable("bad json") from error
        if not isinstance(data, dict):
            raise LLMUnavailable("bad json")
        return data

    return _ask({
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
        "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}},
        "max_completion_tokens": 3000,
    }, read, timeout, purpose)


def choose_tool(system: str, history: list[Turn], text: str, tools: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    """문장에 맞는 기능 이름과 값을 돌려줍니다. 실행은 하지 않습니다."""
    def read(message: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        try:
            calls = message["tool_calls"]
            name, args = calls[0]["function"]["name"], json.loads(calls[0]["function"]["arguments"] or "{}")
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise LLMUnavailable("no tool call") from error
        if len(calls) != 1 or not isinstance(args, dict) or name not in {t["function"]["name"] for t in tools}:
            raise LLMUnavailable("bad tool call")
        return name, args

    return _ask({
        "messages": [{"role": "system", "content": system},
                     *({"role": turn.role, "content": turn.text} for turn in history),
                     {"role": "user", "content": text}],
        "tools": tools,
        "tool_choice": "required",
        "max_completion_tokens": 800,
    }, read)
