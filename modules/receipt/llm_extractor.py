"""OCR이 읽은 영수증 글자에서 상품만 골라 식재료 이름·수량·금액을 찾음 (LLM).

사진은 보내지 않고 읽은 글자만 보냅니다. 카드·전화번호·주소 같은 줄은 빼고 보냅니다.
결과는 초안이며 사용자가 확인·확정해야 저장됩니다. LLM을 쓸 수 없으면 LLMUnavailable을 냅니다.
"""
import re
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from shared.llm import LLMUnavailable, ask_json

from .keywords import extract as standard_name

# 상품과 상관없고 개인정보가 있을 수 있는 줄
_PRIVATE = re.compile(
    r"사업자|대표|전화|TEL|주소|카드|승인|회원|고객|포인트|현금영수증|영수증\s*번호|거래\s*번호|계산원|담당|캐셔|가맹점"
    r"|\d{2,4}[-)]\s?\d{3,4}-\d{4}|(?<!\d)0\d{1,2}\s\d{3,4}\s\d{4}|\d{4}[-*]+[\d*]{4}|\*{3,}|(?:특별시|광역시|[가-힣]+(?:시|군|구))\s+[가-힣\d]+(?:로|길|동)\b", re.IGNORECASE)

SYSTEM = """너는 한국 마트 영수증 해석기다. OCR로 읽은 줄(번호: 글자)에서 실제로 산 상품만 찾는다. 글자가 조금 틀리게 읽혔을 수 있다.
- 합계, 세금, 할인, 결제, 봉투, 배송비, 교환·환불 안내, 매장 정보는 상품이 아니다.
- line: 상품 이름이 있는 줄 번호. 같은 상품을 두 번 넣지 않는다.
- name: 상품 이름. 틀리게 읽힌 글자가 분명하면 고친다. 단가·수량·금액은 뺀다.
- ingredient: 기본 재료는 일반적인 식재료 이름(예: 매일두유 950ml → 두유, 옛날통밀식빵 → 식빵). 과자·아이스크림·라면·음료처럼 상품 이름으로 부르는 가공식품은 브랜드·용량을 뺀 상품 이름 그대로(예: 농심 새우깡 90g → 새우깡, 빙그레 메로나 → 메로나). 먹는 것이 아니면 null.
- quantity: 산 개수. 용량(950ml)이나 묶음 수(10개입)가 아니다. 상품 이름 다음 줄에 '단가 수량 금액'이 나올 수 있다. 적혀 있지 않으면 null.
- amount: 그 상품에 적힌 금액(단가×수량). 없으면 null."""

# 영수증 상품 목록은 답(JSON)이 길어 OpenAI는 6초를 넘기기도 함 → 이 요청만 넉넉히
RECEIPT_TIMEOUT = 40

SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "line": {"type": "integer"},
            "name": {"type": "string"},
            "ingredient": {"type": ["string", "null"]},
            "quantity": {"type": ["number", "null"]},
            "amount": {"type": ["integer", "null"]},
        },
        "required": ["line", "name", "ingredient", "quantity", "amount"],
        "additionalProperties": False,
    }}},
    "required": ["items"],
    "additionalProperties": False,
}


class _Item(BaseModel):
    model_config = ConfigDict(extra="ignore")

    line: int
    name: str = Field(min_length=1, max_length=100)
    ingredient: str | None = Field(None, max_length=50)
    quantity: float | None = Field(None, gt=0, le=9999)
    amount: int | None = None


class _Answer(BaseModel):
    items: list[_Item] = Field(max_length=100)


@dataclass
class ExtractedProduct:
    row: int  # rows에서 상품 이름이 있는 줄 (0부터)
    name: str
    ingredient: str | None
    quantity: float | None
    amount: int | None


def rows_to_send(rows: list[str]) -> str:
    return "\n".join(f"{i}: {row}" for i, row in enumerate(rows, 1) if not _PRIVATE.search(row))


def _numbers(text: str) -> set[int]:
    return {int(n) for n in re.findall(r"\d+", re.sub(r"(?<=\d)[,.]\s?(?=\d{3}(?!\d))", "", text))}


_PRICE = re.compile(r"\d{1,3}(?:[,.]\s?\d{3})+(?!\d)")


def _price_and_amount(rows: list[str], row: int) -> tuple[int, int] | None:
    """상품 줄이나 바로 다음 줄의 (단가, 금액). 줄 끝의 가격 두 개"""
    for text in rows[row : row + 2]:
        prices = [int(re.sub(r"\D", "", p)) for p in _PRICE.findall(text)]
        if len(prices) >= 2:
            return prices[-2], prices[-1]
        if prices:
            return None
    return None


def printed_name(row: str) -> str:
    """영수증에 적힌 상품 이름 그대로 (앞 번호와 뒤의 가격만 뺌)"""
    name = re.sub(r"^\s*\d{2,3}\s+", "", _PRICE.split(row)[0])
    return re.sub(r"\s+", " ", name).strip(" -:·") or row.strip()


def extract(rows: list[str]) -> list[ExtractedProduct]:
    try:
        answer = _Answer.model_validate(ask_json(SYSTEM, rows_to_send(rows), SCHEMA, timeout=RECEIPT_TIMEOUT))
    except ValidationError as error:
        raise LLMUnavailable("bad answer") from error
    found: dict[int, ExtractedProduct] = {}
    for item in answer.items:
        row = item.line - 1
        if 0 < row < len(rows) and not re.search(r"[가-힣a-zA-Z]{2}", rows[row]):
            row -= 1  # 가격만 있는 줄을 골랐으면 바로 위가 상품 이름
        if not 0 <= row < len(rows) or _PRIVATE.search(rows[row]) or row in found:
            continue  # 없는 줄을 지어냈거나 같은 줄을 두 번 답함
        near = " / ".join(rows[row : row + 3])
        amount = item.amount if item.amount in _numbers(near) else None  # 영수증에 없는 금액은 쓰지 않음
        quantity = item.quantity
        # OCR은 수량 1을 빠뜨리거나 7로 읽는 일이 많아, 단가와 금액이 있으면 나눠서 구함
        if prices := _price_and_amount(rows, row):
            price, total = prices
            if price and total % price == 0 and 1 <= total // price <= 99:
                quantity, amount = total // price, total
        ingredient = (item.ingredient or "").strip() or None
        found[row] = ExtractedProduct(row, item.name.strip(), standard_name(ingredient) or standard_name(item.name) or ingredient, quantity, amount)
    return [found[row] for row in sorted(found)]
