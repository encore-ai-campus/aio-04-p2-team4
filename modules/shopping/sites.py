"""장보기 마트(사이트) 목록.

기본 4곳(배민 B마트·마켓컬리·쿠팡·하나로마트)과 '미지정'으로 시작하고, 사용자가 마트를 추가·이름 수정·제거할 수 있습니다.
메모리에 저장합니다(서버 재시작 시 기본값으로 초기화). DB가 정해지면 이 저장소만 교체합니다.
"""
import re
from dataclasses import dataclass, field
from threading import RLock
from shared.database import connection, current_fridge, enabled
from psycopg.types.json import Jsonb

UNASSIGNED = "unassigned"


@dataclass
class SiteRecord:
    code: str
    label: str  # 전체 이름 (응답 문장에 사용)
    short_label: str  # 필터 칩에 쓰는 짧은 이름
    builtin: bool = False
    aliases: list[str] = field(default_factory=list)  # 기본 마트의 원래 별칭 (이름을 바꿔도 유지)


DEFAULT_SITES = [
    SiteRecord("bmart", "배민 B마트", "B마트", True, ["배민 b마트", "배민b마트", "배민 비마트", "배민비마트", "b마트", "비마트", "배민"]),
    SiteRecord("kurly", "마켓컬리", "컬리", True, ["마켓 컬리", "마켓컬리", "컬리"]),
    SiteRecord("coupang", "쿠팡", "쿠팡", True, ["쿠팡"]),
    SiteRecord("hanaro", "하나로마트", "하나로", True, ["하나로 마트", "하나로마트", "하나로"]),
]


class SiteError(ValueError):
    """사용자에게 보여줄 수 있는 마트 관리 오류."""


def _clean(label: str) -> str:
    return re.sub(r"\s+", " ", label).strip()


def _default_records() -> list[SiteRecord]:
    return [SiteRecord(UNASSIGNED, "미지정", "미지정", True, [])] + [
        SiteRecord(r.code, r.label, r.short_label, True, list(r.aliases)) for r in DEFAULT_SITES]


class SiteRegistry:
    """마트 목록. DB를 쓰면 로그인한 냉장고마다 따로 기억한다 (shared.database.current_fridge)."""

    def __init__(self) -> None:
        self.lock = RLock()
        self._cache: dict[str, list] = {}  # 냉장고 id → [마트 dict, 다음 번호]
        self.reset()

    def reset(self) -> None:
        with self.lock:
            self._cache.clear()

    def _state(self) -> list:
        key = str(current_fridge() or "") if enabled() else ""
        with self.lock:
            if key not in self._cache:
                self._cache[key] = self._load(key)
            return self._cache[key]

    def _load(self, key: str) -> list:
        records = _default_records()
        if enabled():
            if not key:
                raise RuntimeError("로그인한 냉장고가 정해지지 않았어요.")
            with connection() as conn, conn.cursor() as cur:
                cur.execute("select code,label,short_label,builtin,aliases from public.shopping_sites")
                rows = cur.fetchall()
                if not rows:  # 새 냉장고: 기본 마트로 시작
                    for r in records:
                        cur.execute("""insert into public.shopping_sites(code,label,short_label,builtin,aliases)
                            values(%s,%s,%s,true,%s)""", (r.code, r.label, r.short_label, Jsonb(r.aliases)))
                else:
                    records = [SiteRecord(**r) for r in rows]
        sites = {r.code: r for r in records}
        following = max((int(m.group(1)) + 1 for code in sites
                         if (m := re.fullmatch(r"site(\d+)", code))), default=1)
        return [sites, following]

    @property
    def _sites(self) -> dict[str, SiteRecord]:
        return self._state()[0]

    @property
    def _next(self) -> int:
        return self._state()[1]

    @_next.setter
    def _next(self, value: int) -> None:
        self._state()[1] = value

    def all(self) -> list[SiteRecord]:
        """미지정은 맨 뒤."""
        with self.lock:
            sites = [s for s in self._sites.values() if s.code != UNASSIGNED]
            return sites + [self._sites[UNASSIGNED]]

    def get(self, code: str) -> SiteRecord | None:
        return self._sites.get(code)

    def exists(self, code: str) -> bool:
        return code in self._sites

    def label(self, code: str) -> str:
        site = self._sites.get(code)
        return site.label if site else "미지정"

    def short_label(self, code: str) -> str:
        site = self._sites.get(code)
        return site.short_label if site else "미지정"

    def aliases(self) -> list[tuple[str, str]]:
        """문장에서 찾을 (별칭 소문자, code). 긴 별칭 먼저."""
        pairs: dict[str, str] = {}
        for site in self.all():
            if site.code == UNASSIGNED:
                continue
            for alias in [*site.aliases, site.label, site.short_label]:
                key = _clean(alias).lower()
                if len(key) >= 2:
                    pairs.setdefault(key, site.code)
        return sorted(pairs.items(), key=lambda p: len(p[0]), reverse=True)

    def _check_label(self, label: str, exclude: str | None = None) -> str:
        label = _clean(label)
        if not label:
            raise SiteError("마트 이름을 입력해 주세요.")
        if len(label) > 20:
            raise SiteError("마트 이름은 20자 이하로 입력해 주세요.")
        key = label.lower()
        for site in self._sites.values():
            if site.code == exclude:
                continue
            names = {site.label.lower(), site.short_label.lower(), *(a.lower() for a in site.aliases)}
            if key in names:
                raise SiteError(f"'{label}'은(는) 이미 있는 마트 이름이에요.")
        return label

    def add(self, label: str) -> SiteRecord:
        with self.lock:
            label = self._check_label(label)
            code = f"site{self._next}"
            while code in self._sites:
                self._next += 1
                code = f"site{self._next}"
            self._next += 1
            record = SiteRecord(code, label, label, False, [])
            if enabled():
                with connection() as conn, conn.cursor() as cur:
                    cur.execute("""insert into public.shopping_sites(code,label,short_label,builtin,aliases)
                        values(%s,%s,%s,false,%s)""", (code,label,label,Jsonb([])))
            self._sites[code] = record
            return record

    def rename(self, code: str, label: str) -> SiteRecord:
        with self.lock:
            site = self._sites.get(code)
            if site is None:
                raise KeyError(code)
            if code == UNASSIGNED:
                raise SiteError("'미지정'은 이름을 바꿀 수 없어요.")
            label = self._check_label(label, exclude=code)
            if enabled():
                with connection() as conn, conn.cursor() as cur:
                    cur.execute("update public.shopping_sites set label=%s,short_label=%s where code=%s", (label,label,code))
            site.label = label
            site.short_label = label
            return site

    def remove(self, code: str) -> SiteRecord:
        with self.lock:
            if code == UNASSIGNED:
                raise SiteError("'미지정'은 제거할 수 없어요.")
            site = self._sites.get(code)
            if site is None:
                raise KeyError(code)
            if enabled():
                with connection() as conn, conn.cursor() as cur:
                    cur.execute("delete from public.shopping_sites where code=%s", (code,))
            self._sites.pop(code)
            return site


sites = SiteRegistry()
