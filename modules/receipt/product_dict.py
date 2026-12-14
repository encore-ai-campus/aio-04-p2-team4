"""상품 사전: 상품 이름(고유명사)과 기본 재료의 집 보관 방법 (무료 · 외부 호출 없음).

- 과자·아이스크림·라면처럼 상품 이름으로 부르는 가공식품은 이름을 그대로 쓰고 보관 방법을 정합니다.
  예: '농심 새우깡 90g' → 새우깡 · 실온, '빙그레 메로나' → 메로나 · 냉동
- 기본 재료(keywords.py의 표준 품목명)는 집에서 보통 두는 곳을 정합니다. 예: 두부 → 냉장, 감자 → 실온
- 상품명에 '냉동·냉장·실온'이 적혀 있으면 그 글자가 가장 먼저입니다.
- 사전에 없으면 억지로 정하지 않고 None (AI 추측이나 사용자 선택에 맡김).
상품을 늘리려면 _PRODUCTS에, 기본 재료는 _BASIC_STORAGE에 추가하세요.
"""
import re

FRIDGE, FREEZER, ROOM = "냉장", "냉동", "실온"

# 보관 방법: 상품 이름들 (공백으로 구분). 이름은 영수증에 붙어 있는 그대로 찾습니다 (띄어쓰기 무시).
_PRODUCTS: dict[str, str] = {
    ROOM: (
        # 과자
        "새우깡 감자깡 고구마깡 양파링 꼬깔콘 포카칩 스윙칩 허니버터칩 오징어집 꼬북칩 콘칩 썬칩 치토스 도리토스 프링글스 "
        "꿀꽈배기 맛동산 바나나킥 죠리퐁 고래밥 자갈치 홈런볼 초코파이 오예스 몽쉘 칸쵸 빼빼로 에이스 버터링 쿠크다스 "
        "다이제 오레오 엄마손파이 칙촉 마가렛트 쌀로별 꽃게랑 포테토칩 예감 웨하스 오감자 눈을감자 치킨팝 썬칩 썬핫스파이시 써윗스파이시 고구마스틱 "
        # 초콜릿·사탕·젤리
        "가나초콜릿 킨더초콜릿 허쉬 페레로로쉐 자일리톨 마이쮸 하리보 츄파춥스 새콤달콤 "
        # 라면·즉석식품·통조림
        "신라면 진라면 짜파게티 너구리 안성탕면 삼양라면 불닭볶음면 비빔면 참깨라면 열라면 오징어짬뽕 진짬뽕 "
        "3분카레 3분짜장 동원참치 "
        # 음료·생수
        "코카콜라 펩시 칠성사이다 포카리스웨트 게토레이 파워에이드 박카스 비타500 밀키스 환타 웰치스 데미소다 트레비 "
        "삼다수 아이시스 백산수 옥수수수염차 헛개차"
    ),
    FREEZER: (
        # 아이스크림
        "메로나 월드콘 붕어싸만코 빵빠레 부라보콘 구구콘 비비빅 누가바 죠스바 수박바 스크류바 돼지바 빠삐코 설레임 폴라포 "
        "탱크보이 투게더 엑설런트 하겐다즈 나뚜루 쌍쌍바 바밤바 메가톤바 옥동자 찰떡아이스 더위사냥 뽕따 거북알 끌레도르 요맘때 티코 "
        # 냉동식품
        "왕교자 물만두 군만두 치킨너겟 동그랑땡 떡갈비"
    ),
    FRIDGE: "비요뜨 야쿠르트 바나나맛우유",
}

# 기본 재료 (keywords.py 표준 품목명) → 집 보관 방법. 없는 이름은 None
_BASIC_STORAGE: dict[str, str] = {
    **dict.fromkeys(
        "두부 순두부 연두부 유부 콩나물 숙주 우유 요거트 치즈 버터 생크림 달걀 메추리알 "
        "대파 쪽파 마늘 생강 당근 무 배추 양배추 상추 깻잎 시금치 부추 오이 애호박 가지 고추 파프리카 피망 브로콜리 양상추 "
        "샐러드 버섯 옥수수 토마토 방울토마토 미나리 "
        "사과 배 딸기 포도 오렌지 레몬 키위 블루베리 참외 복숭아 자두 자몽 감 "
        "돼지고기 삼겹살 목살 소고기 불고기 갈비 닭고기 닭가슴살 닭다리 오리고기 베이컨 소시지 햄 "
        "고등어 갈치 연어 오징어 바지락 굴 어묵 맛살 명란 "
        "떡 떡볶이 우동 김치 김밥 밀키트 된장 고추장 쌈장 고춧가루 드레싱 주스 맥주 막걸리".split(), FRIDGE),
    **dict.fromkeys("새우 만두 피자 돈까스 아이스크림".split(), FREEZER),
    **dict.fromkeys(
        "두유 감자 고구마 양파 단호박 바나나 귤 수박 망고 파인애플 아보카도 참치 김 미역 다시마 멸치 "
        "쌀 현미 잡곡 즉석밥 밀가루 부침가루 튀김가루 식빵 빵 라면 국수 파스타 당면 시리얼 "
        "간장 소금 설탕 식초 후추 참기름 들기름 식용유 올리브유 마요네즈 케첩 소스 잼 꿀 땅콩버터 "
        "생수 탄산수 콜라 사이다 커피 과자 초콜릿 젤리 소주 와인".split(), ROOM),
}

_INDEX = {name: storage for storage, names in _PRODUCTS.items() for name in names.split()}
_ORDERED = sorted(_INDEX, key=len, reverse=True)  # 긴 이름 먼저: '매운새우깡'보다 '새우깡'이 짧으면 긴 쪽 우선
_WRITTEN = (("냉동", FREEZER), ("냉장", FRIDGE), ("실온", ROOM), ("상온", ROOM))


def _plain(raw_name: str | None) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]+", "", raw_name or "")


def product(raw_name: str | None) -> tuple[str, str] | None:
    """상품 이름 사전에서 찾기 → (쓸 이름, 보관 방법). 예: '농심 새우깡 90g' → ('새우깡', '실온')."""
    text = _plain(raw_name)
    for name in _ORDERED:
        if name in text:
            return name, _INDEX[name]
    return None


def written_storage(raw_name: str | None) -> str | None:
    """상품명에 직접 적힌 보관 표시. 예: '냉동 삼겹살 500g' → 냉동."""
    text = _plain(raw_name)
    for word, storage in _WRITTEN:
        if word in text:
            return storage
    return None


def basic_storage(standard_name: str | None) -> str | None:
    """기본 재료 이름의 보관 방법. 예: 두부 → 냉장."""
    return _BASIC_STORAGE.get((standard_name or "").strip())


def storage(raw_name: str | None, standard_name: str | None = None) -> str | None:
    """사전으로 정한 보관 방법: 적힌 글자 → 상품 이름 → 기본 재료. 모르면 None."""
    found = product(raw_name)
    return written_storage(raw_name) or (found[1] if found else None) or basic_storage(standard_name)
