"""영수증 상품명 ↔ 장보기 항목·마트 연결 후보 계산 (저장 안 함, 규칙 기반).

이름과 수량 단위가 분명히 맞는 후보는 자동 연결하고, 애매한 후보는 사용자가 고릅니다.
"""
import re

from modules.shopping.schemas import ShoppingItem

from . import keywords
from .schemas import LinkCandidate, ReceiptLine

_SIZE = re.compile(r"(\d+(?:\.\d+)?\s*(?:kg|g|ml|mL|l|L|개입|묶음|봉지|상자|박스|포기|마리|입|구|매|봉|팩|개|단|망|통|병|캔|알|장|포|ea|EA))\s*$")
_COUNT_UNITS = frozenset({"개", "모", "팩", "봉", "봉지", "묶음", "단", "망", "통", "병", "캔", "상자", "박스", "포기", "알", "장", "마리", "포", "입", "개입", "ea", "EA"})


def key_of(text: str | None) -> str:
    """비교용 키: 공백·기호 제거, 소문자."""
    return re.sub(r"[\s\W_]+", "", (text or "").lower())


def count_units_match(receipt_unit: str | None, shopping_unit: str | None) -> bool:
    """포장·개수 단위의 1:1 연결. 식재료 이름이 일치할 때만 호출한다."""
    return bool(receipt_unit in _COUNT_UNITS and shopping_unit in _COUNT_UNITS)


def shopping_quantity(quantity: float | None, receipt_unit: str | None, shopping_unit: str | None) -> float | None:
    """영수증 수량을 장보기 단위로 환산. 다른 종류의 단위는 추측하지 않는다."""
    if quantity is None or not receipt_unit or not shopping_unit:
        return None
    if receipt_unit == shopping_unit or count_units_match(receipt_unit, shopping_unit):
        return quantity
    scales = {"g": ("weight", 1), "kg": ("weight", 1000),
              "ml": ("volume", 1), "mL": ("volume", 1), "L": ("volume", 1000), "l": ("volume", 1000)}
    source, target = scales.get(receipt_unit), scales.get(shopping_unit)
    if source and target and source[0] == target[0]:
        return round(quantity * source[1] / target[1], 6)
    return None


def auto_match_score(line: ReceiptLine, item: ShoppingItem) -> int:
    """같은 식재료 중 영수증 상품명에 가장 가까운 장보기 항목을 우선한다."""
    raw = key_of(line.raw_name)
    size = key_of(split_size(line.raw_name))
    raw_without_size = raw[:-len(size)] if size and raw.endswith(size) else raw
    name, ingredient, standard = key_of(item.name), key_of(item.ingredient_name), key_of(line.standard_name)
    if name and name in (raw, raw_without_size):
        return 4
    if standard and standard == name:
        return 3
    if standard and standard == ingredient:
        return 2
    if name and raw and name in raw and (not standard or standard in name or standard == ingredient):
        return 1
    return 0


def split_size(raw_name: str | None) -> str | None:
    """원문 끝의 용량 표기만 분리 ('… 두부 300g' → '300g'). 없으면 None. 원문은 바꾸지 않음."""
    if not raw_name:
        return None
    match = _SIZE.search(raw_name.strip())
    return match.group(1).replace(" ", "") if match else None


def completed_name(raw_name: str | None, full_name: str | None) -> str | None:
    """AI가 알려 준 전체 상품명이 '잘린 원문을 이어 쓴 것'일 때만 돌려줌 (원문 글자로 시작하고 더 김).
    예: '오리온 치킨팝 닭' + '오리온 치킨팝 닭강정' → 사용. 원문과 다른 상품을 지어낸 답은 버림."""
    if not raw_name or not full_name:
        return None
    full = re.sub(r"\s+", " ", full_name).strip()[:60]
    head, size = key_of(raw_name), key_of(split_size(raw_name))
    if size and head.endswith(size):
        head = head[: -len(size)]
    whole = key_of(full)
    return full if head and whole.startswith(head) and len(whole) > len(head) else None


def standard_name_suggestions(line: ReceiptLine, items: list[ShoppingItem], learned: dict | None) -> list[str]:
    """표준 품목명 제안: 지난번 확정값, 원문에 이름이 들어 있는 장보기 항목, 품목 키워드 사전. 사용자가 눌러야 적용."""
    out: list[str] = []
    if learned and learned.get("standard_name"):
        out.append(learned["standard_name"])
    raw = key_of(line.raw_name)
    for item in items:
        name = item.name
        if raw and key_of(name) and key_of(name) in raw and name not in out:
            out.append(name)
    out.extend(name for name in keywords.suggest(line.raw_name) if name not in out)
    return out[:4]


def link_candidates(line: ReceiptLine, items: list[ShoppingItem], learned: dict | None) -> list[LinkCandidate]:
    """연결 후보: 아직 다 사지 않은 장보기 항목 중 원문/표준명/지난번 확정 연결과 이름이 맞는 것."""
    raw = key_of(line.raw_name)
    std = key_of(line.standard_name)
    learned_name = key_of((learned or {}).get("link_name"))
    found: list[tuple[int, LinkCandidate]] = []
    for item in items:
        if item.done:
            continue
        name = key_of(item.name)
        if not name:
            continue
        if learned_name and name == learned_name:
            reason, rank = "지난번 확정 연결", 0
        elif std and std in (name, key_of(item.ingredient_name)):
            reason, rank = "표준 품목명 일치", 1
        elif auto_match_score(line, item) > 0:
            reason, rank = "이름 포함", 2
        else:
            continue
        unit_matches = bool(line.unit) and line.unit == item.unit
        found.append((rank * 2 + (0 if unit_matches else 1), LinkCandidate(
            item_id=item.id, name=item.name, site_label=item.site_label, remaining=item.remaining_to_buy,
            unit=item.unit, unit_matches=unit_matches, on_hold=item.on_hold, reason=reason,
        )))
    found.sort(key=lambda pair: (pair[0], pair[1].item_id))
    return [candidate for _, candidate in found][:6]

