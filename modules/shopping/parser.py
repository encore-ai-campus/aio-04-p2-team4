"""장보기 문장 해석 (규칙 기반).

이 파일은 문장 → ParsedCommand 변환만 합니다. 저장·변경은 하지 않습니다.
LLM을 켜면 llm_parser.py가 먼저 해석하고, LLM을 쓸 수 없을 때 이 파일이 대신합니다.

지원 문장은 README의 '대화 입력' 표를 참고하세요. 자유로운 한국어를 모두 이해하지는 못합니다.
"""
import re
from dataclasses import dataclass, field

from .sites import sites as site_registry

# 마트 별칭은 sites.py가 관리합니다 (사용자가 추가·이름 수정한 마트 포함).

UNITS = (
    "봉지|kg|ml|mL|개|팩|모|병|봉|캔|단|g|l|L|통|판|마리|줄|송이|알|포기|근|묶음|박스|상자|세트|인분|컵|장|망|구"
)
_NUMERAL_WORDS = {
    "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10, "반": 0.5,
}
# 숫자 수량: "2개", "1.5kg", "3" / 한글 수량은 단위 필수: "두 개", "한팩", "반 모"
_QTY_DIGIT = re.compile(rf"(?<![\d가-힣a-zA-Z.])(\d+(?:\.\d+)?)\s*({UNITS})?(?![a-zA-Z\d])")
_QTY_WORD = re.compile(rf"(?<![가-힣])(다섯|여섯|일곱|여덟|아홉|한|두|세|네|열|반)\s*({UNITS})(?![가-힣a-zA-Z])")
_AMOUNT = re.compile(r"(\d[\d,]*)\s*원(?:에|으로|어치|짜리)?")

_BOUGHT = r"(샀|사 ?왔|구매했|구입했|결제했|주문했)"
INTENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("purchase_cancel", re.compile(r"(산|샀던|구매한|구매)\s*(거|것|기록)?\s*(을|를)?\s*취소")),
    ("unhold", re.compile(r"(보류\S*\s*(해제|풀어|취소|그만))|(다시\s*.*(넣어|추가|올려|살\s*것|살게|살래|사야))")),
    ("hold", re.compile(r"(보류|나중에\s*(살|사))")),
    ("history", re.compile(
        rf"((뭐|뭘|무엇|어떤|언제|얼마|목록|내역|기록).*{_BOUGHT})|({_BOUGHT}\S*\s*\?)|(구매\s*(기록|내역)|산\s*(거|것)\s*(목록|내역|보여))"
    )),
    ("delete", re.compile(r"(빼줘|빼 줘|삭제|지워|지워줘|없애)")),
    ("purchase", re.compile(r"(샀어|샀다|샀음|샀습니다|샀어요|사왔|사 왔|구매했|구입했|결제했|주문했|구매 완료|구매완료)")),
    ("cart", re.compile(r"(담았|넣었|담음|담아놨|담아 놨|넣어놨|넣어 놨|담아뒀|담아 뒀)")),
    ("update", re.compile(r"(으로|로)\s*(바꿔|수정|변경|고쳐|해줘|해 줘)")),
    ("query", re.compile(r"(\?|뭐|뭘|무엇|몇|남았|남은|보여|알려|목록|얼마나|확인)")),
    ("add", re.compile(r"(추가|사야|살게|살래|살 거야|살거야|적어|넣어줘|넣어 줘|담아줘|담아 줘|필요해|필요함)")),
]

# 품목 이름에서 빼는 말 (문맥어·동사·조사). 토큰 전체가 일치할 때만 지웁니다.
_CONTEXT_WORDS = re.compile(
    r"^(장바구니\S*|장보기\S*|목록\S*|계획\S*|수량\S*|리스트\S*|에서|에|의|구매|구매를|구입|"
    r"담았\S*|넣었\S*|담음|담아\S*|넣어\S*|샀\S*|사왔\S*|사|구매했\S*|구입했\S*|결제했\S*|주문했\S*|완료\S*|"
    r"추가\S*|사야\S*|살게\S*|살래\S*|살|살거\S*|살것\S*|적어\S*|필요\S*|"
    r"바꿔\S*|수정\S*|변경\S*|고쳐\S*|빼줘|빼|삭제\S*|지워\S*|없애\S*|취소\S*|"
    r"뭐\S*|뭘|무엇\S*|남았\S*|남은|거|거야|것|기록\S*|있\S*|보여\S*|알려\S*|얼마\S*|확인\S*|"
    r"아직|몇|돼|돼\?|해|해줘|줘|좀|다|더|오늘\S*|방금|이번\S*|그리고|으로|로|해 줘|개|산|"
    r"보류\S*|다시|나중에|해제\S*|풀어\S*|것에|살것에|올려\S*|"
    r"지난\S*|저번\S*|어제\S*|그저께\S*|최근\S*|요즘|주|주에|달|달에|일주일\S*|한달\S*|동안|사이|중|내가|우리)$"
)
_TRAILING_PARTICLE = re.compile(r"(을|를|은|는|도|이랑|랑|하고|으로|로)$")


# 구매 기록 조회 기간
PERIODS: list[tuple[str, re.Pattern[str]]] = [
    ("last_week", re.compile(r"(지난|저번)\s*주")),
    ("this_week", re.compile(r"이번\s*주")),
    ("last_month", re.compile(r"(지난|저번)\s*달")),
    ("this_month", re.compile(r"이번\s*달")),
    ("day_before_yesterday", re.compile(r"그저께|그제")),
    ("yesterday", re.compile(r"어제")),
    ("today", re.compile(r"오늘")),
    ("recent_7", re.compile(r"(최근|요즘)|일주일")),
]


@dataclass
class ParsedCommand:
    intent: str  # add | cart | purchase | purchase_cancel | update | delete | query | hold | unhold | history | unknown
    raw: str
    site: str | None = None  # 마트 코드
    site_conflict: bool = False  # 사이트가 둘 이상 언급됨
    item: str | None = None
    quantity: float | None = None
    unit: str | None = None
    amount: int | None = None
    target: str = "planned"  # update에서 바꿀 값: planned | cart
    cart_mode: str = "set"  # cart: set('2모 담았어' → 그 값으로) | add('1모 더 담았어' → 더하기)
    period: str | None = None  # history 조회 기간
    notes: list[str] = field(default_factory=list)
    engine: str = "rule"  # rule | llm. LLM이 해석한 변경은 모두 확인받은 뒤 저장
    selected_intent: str | None = None
    policy_correction: str | None = None


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def find_quantity(text: str) -> tuple[float | None, str | None, tuple[int, int] | None]:
    """문장에서 첫 수량을 찾습니다. (수량, 단위, 위치)"""
    candidates = []
    for match in _QTY_DIGIT.finditer(text):
        candidates.append((match.start(), float(match.group(1)), match.group(2), match.span()))
    for match in _QTY_WORD.finditer(text):
        candidates.append((match.start(), float(_NUMERAL_WORDS[match.group(1)]), match.group(2), match.span()))
    if not candidates:
        return None, None, None
    candidates.sort(key=lambda c: c[0])
    _, qty, unit, span = candidates[0]
    return qty, unit, span


def split_name_quantity(text: str) -> tuple[str, float | None, str | None]:
    """'우유 1팩' -> ('우유', 1.0, '팩'). 끝에 붙은 수량만 분리합니다."""
    text = normalize_text(text)
    qty, unit, span = find_quantity(text)
    if span is None or span[1] != len(text) or span[0] == 0:
        return text, None, None
    return text[: span[0]].strip(), qty, unit


_STORE_WORD = re.compile(r"(?<!\S)\S*(마트|몰|슈퍼|시장|편의점|백화점)(에서|에|서)?(는|도)?(?=\s|$)")


def _find_site(text: str) -> tuple[str | None, bool, str]:
    lowered = text.lower()
    found: list[str] = []
    for alias, site in site_registry.aliases():
        while alias in lowered:
            index = lowered.index(alias)
            found.append(site)
            lowered = lowered[:index] + " " * len(alias) + lowered[index + len(alias):]
            text = text[:index] + " " * len(alias) + text[index + len(alias):]
    # 목록에 없는 가게 이름(동네마트에, 시장에서 등)도 품목 이름에서 뺌 (마트 구분 기능은 없앴음)
    text = _STORE_WORD.sub(lambda m: " " * len(m.group(0)), text)
    sites = set(found)
    if len(sites) > 1:
        return None, True, text
    return (sites.pop() if sites else None), False, text


def _clean_item(words: list[str]) -> str | None:
    kept = []
    for word in words:
        word = word.strip(".,!?~")
        if not word:
            continue
        if _CONTEXT_WORDS.match(word):
            continue
        stripped = _TRAILING_PARTICLE.sub("", word) if len(word) > 1 else word
        stripped = re.sub(r"(에서|에)$", "", stripped) if len(stripped) > 2 else stripped
        if not stripped or _CONTEXT_WORDS.match(stripped):
            continue
        kept.append(stripped)
    name = " ".join(kept).strip()
    return name or None


def parse_command(text: str) -> ParsedCommand:
    raw = normalize_text(text)
    intent = "unknown"
    for name, pattern in INTENT_PATTERNS:
        if pattern.search(raw):
            intent = name
            break

    from shared.chat_intent_policy import explicit_shopping_add
    selected=intent
    if explicit_shopping_add(raw): intent='add'
    command = ParsedCommand(intent=intent, raw=raw,selected_intent=selected,
        policy_correction='explicit_add' if selected!=intent else None)
    if intent=='add' and explicit_shopping_add(raw) and len(list(_QTY_DIGIT.finditer(raw)))+len(list(_QTY_WORD.finditer(raw)))>1:
        command.intent='unknown';command.notes=['several'];command.policy_correction='multiple_items'
    command.site, command.site_conflict, rest = _find_site(raw)

    amount_match = _AMOUNT.search(rest)
    if amount_match:
        command.amount = int(amount_match.group(1).replace(",", ""))
        rest = rest[: amount_match.start()] + " " + rest[amount_match.end():]

    qty, unit, span = find_quantity(rest)
    if span is not None:
        command.quantity, command.unit = qty, unit
        before = rest[: span[0]]
        after = rest[span[1]:]
    else:
        before, after = rest, ""

    if intent == "update" and "장바구니" in raw:
        command.target = "cart"
    if intent == "cart" and re.search(r"(더|추가로)\s*(담았|넣었|담아|넣어)", raw):
        command.cart_mode = "add"
    if intent == "history":
        for period, pattern in PERIODS:
            if pattern.search(raw):
                command.period = period
                break

    # 품목은 보통 수량 앞에 옵니다. 앞에서 못 찾으면 뒤도 봅니다.
    command.item = _clean_item(before.split()) or _clean_item(after.split())
    return command
