"""외부 API의 키와 원문 오류를 노출하지 않는 JSON 통신."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from .config import RecipeError


def post_json(url: str, key: str, payload: dict, label: str) -> dict:
    request = Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=35) as response:
            result = json.load(response)
        if not isinstance(result, dict):
            raise ValueError("invalid JSON object")
        return result
    except HTTPError as error:
        if error.code == 429:
            raise RecipeError(f"{label} 사용 한도에 도달했어요. 잠시 후 다시 시도해 주세요.", 429) from None
        raise RecipeError(f"{label} 연결에 실패했어요. API 키와 모델 설정을 확인해 주세요.") from None
    except (URLError, TimeoutError, OSError, ValueError):
        raise RecipeError(f"{label} 응답을 받지 못했어요. 연결 상태를 확인해 주세요.") from None
