"""영수증 사진을 이미지 AI가 직접 읽기 (RECEIPT_LLM_PROVIDER 순서, 예: Gemini → OpenAI).

EasyOCR 글자가 깨지는 영수증도 인쇄된 상품명·수량·금액·할인·결제 총액을 한 번에 받습니다.
답은 그대로 믿지 않고 형식·범위를 확인한 값만 씁니다. 사진은 새 JPEG로 다시 만들어 위치 정보(EXIF)를 지웁니다.
"""
import base64
import io
import re
from datetime import date

from shared import llm

from .recognizer import RecognitionError, RecognitionResult, RecognizedLine
_STORAGES = ("냉장", "냉동", "실온")

PROMPT = """한국 마트·온라인 장보기 영수증 사진을 읽어 JSON 하나로만 답하세요.
{"store": 구매처 이름 또는 null, "purchased_on": "YYYY-MM-DD" 또는 null, "paid_total": 실제 결제 총액(원, 정수) 또는 null,
 "items": [{"name": 영수증에 인쇄된 상품명 그대로, "quantity": 수량(숫자), "unit": 개·팩·봉·병·캔·모·단·kg·g 중 알맞은 것 또는 null,
            "amount": 그 줄 금액(원, 정수, 할인은 음수), "kind": "product" | "discount" | "fee",
            "food": 먹는 것이면 true, 세제·휴지·봉투처럼 먹지 않는 것이면 false,
            "full_name": 상품명이 잘려 끝까지 인쇄되지 않았으면 알고 있는 전체 상품명, 잘리지 않았으면 null,
            "ingredient": 먹는 상품의 이름 또는 null(먹는 것이 아니면),
            "storage": "냉장" | "냉동" | "실온" | null}]}
규칙: 사진에 보이는 줄만 영수증 순서대로 쓰고 추측으로 만들지 마세요. 할인·행사(1+1, 번들, 할인)는 kind=discount, 금액은 음수.
봉투·배송비는 fee. 전화번호·주소·카드번호·승인번호는 쓰지 마세요. 금액은 사진에 보이는 숫자만 쓰세요.
ingredient는 기본 재료면 일반 이름(예: 풀무원 국산콩두부 → 두부, 서울우유 1L → 우유), 과자·아이스크림·라면·음료처럼
상품 이름으로 부르는 가공식품이면 브랜드·용량을 뺀 상품 이름 그대로 쓰세요(예: 농심 새우깡 90g → 새우깡, 빙그레 메로나 → 메로나).
storage는 상품(product)에만, 집에서 보관할 때 기준으로 고르세요 (예: 우유=냉장, 냉동만두=냉동, 아이스크림=냉동, 과자=실온, 라면=실온)."""

TIMEOUT = 40  # 최대로 기다리는 시간. 보통 Gemini 4초 안팎, OpenAI 10초 안팎
_KINDS = {"product", "discount", "fee"}


def _text(value, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = re.sub(r"\s+", " ", value).strip()
    return value[:limit] or None


def _int(value, low: int, high: int) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and re.fullmatch(r"-?[\d,]+", value.strip()):
        value = int(value.replace(",", ""))
    return value if isinstance(value, int) and low <= value <= high else None


def _qty(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 < value <= 10_000 else None


def _date(value) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _jpeg_url(image: bytes) -> str:
    from PIL import Image

    picture = Image.open(io.BytesIO(image)).convert("RGB")
    picture.thumbnail((1600, 1600))
    out = io.BytesIO()
    picture.save(out, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def parse_answer(data: dict, provider: str) -> RecognitionResult:
    """AI 답 → 인식 결과. 이상한 값은 버리고(확인 필요로 남김), 상품 줄이 하나도 없으면 RecognitionError."""
    result = RecognitionResult(engine=f"{provider}-vision")
    result.store_raw = _text(data.get("store"), 60)
    result.purchased_on = _date(data.get("purchased_on"))
    result.paid_total = _int(data.get("paid_total"), 0, 100_000_000)
    items = data.get("items") if isinstance(data.get("items"), list) else []
    for item in items[:100]:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name"), 100)
        if not name:
            continue
        kind = item.get("kind") if item.get("kind") in _KINDS else "product"
        amount = _int(item.get("amount"), -100_000_000, 100_000_000)
        if kind == "discount" and amount is not None:
            amount = -abs(amount)
        elif kind != "discount" and amount is not None and amount < 0:
            amount = None
        product = kind == "product"
        result.lines.append(RecognizedLine(
            raw_name=name, kind=kind, line_amount=amount,
            quantity=_qty(item.get("quantity")) if product else None,
            unit=(_text(item.get("unit"), 10) or "개") if product else None,
            ingredient=_text(item.get("ingredient"), 30) if product else None,
            not_food=product and item.get("food") is False,
            full_name=_text(item.get("full_name"), 60) if product else None,
            storage=item.get("storage") if product and item.get("storage") in _STORAGES else None))
    if not any(line.kind == "product" for line in result.lines):
        raise RecognitionError("사진에서 상품 줄을 찾지 못했어요.")
    return result


def enabled() -> bool:
    return llm.vision_enabled("receipt")


def read_receipt(image: bytes) -> RecognitionResult:
    """사진 → 인식 결과. AI를 쓸 수 없거나 모두 실패하면 LLMUnavailable, 상품이 없으면 RecognitionError."""
    data, provider = llm.vision_json(PROMPT, "이 영수증을 JSON으로 정리해 주세요.", _jpeg_url(image), TIMEOUT)
    return parse_answer(data, provider)
