"""장보기 데이터 저장소.

DB(shared/database)가 정해지기 전까지 메모리에 저장합니다. 서버를 재시작하면 초기화됩니다.
DB가 정해지면 이 클래스만 같은 메서드로 교체하면 service/chat/router는 그대로 사용할 수 있습니다.
"""
from dataclasses import dataclass, field
from datetime import datetime
from threading import RLock
from typing import Any

from .schemas import ItemSource, ShoppingItem


@dataclass
class PendingAction:
    """대화에서 확인 버튼을 기다리는 변경."""

    token: str
    kind: str  # "purchase" | "delete" | "command"(LLM이 해석한 추가·수량·보류. 내용은 result["command"])
    item_id: int  # 새로 추가하는 품목은 0
    quantity: float | None
    amount: int | None
    created_at: datetime
    expires_at: datetime
    status: str = "pending"  # pending | applied | cancelled
    result: dict[str, Any] = field(default_factory=dict)


class InMemoryShoppingRepository:
    def __init__(self) -> None:
        self._items: dict[int, ShoppingItem] = {}
        self._excluded: set[str] = set()
        self._requests: dict[str, Any] = {}  # 처리한 request_id/import_id -> 결과
        self._pending: dict[str, PendingAction] = {}
        self._next_id = 1
        self.lock = RLock()  # service가 "읽고-계산하고-쓰기"를 한 번에 묶을 때 사용

    # ---- 장보기 항목 ----

    def list_items(self) -> list[ShoppingItem]:
        with self.lock:
            return list(self._items.values())

    def get(self, item_id: int) -> ShoppingItem | None:
        return self._items.get(item_id)

    def add(
        self,
        *,
        name: str,
        site: str,
        planned_qty: float,
        unit: str,
        url: str | None,
        memo: str | None,
        source: ItemSource,
        purchased_qty: float = 0,
        legacy_text: str | None = None,
        ingredient_name: str | None = None,
    ) -> ShoppingItem:
        with self.lock:
            now = datetime.now()
            item = ShoppingItem(
                id=self._next_id,
                name=name,
                ingredient_name=ingredient_name,
                site=site,
                planned_qty=planned_qty,
                unit=unit,
                purchased_qty=purchased_qty,
                url=url,
                memo=memo,
                source=source,
                legacy_text=legacy_text,
                created_at=now,
                updated_at=now,
            )
            self._items[item.id] = item
            self._next_id += 1
            return item

    def save(self, item: ShoppingItem) -> ShoppingItem:
        with self.lock:
            item = item.model_copy(update={"updated_at": datetime.now()})
            self._items[item.id] = item
            return item

    def delete(self, item_id: int) -> bool:
        with self.lock:
            return self._items.pop(item_id, None) is not None

    # ---- 중복 요청 방지 ----

    def get_request(self, request_id: str) -> Any | None:
        return self._requests.get(request_id)

    def save_request(self, request_id: str, result: Any) -> None:
        with self.lock:
            self._requests[request_id] = result

    # ---- 확인 대기 ----

    def add_pending(self, action: PendingAction) -> None:
        with self.lock:
            self._pending[action.token] = action

    def get_pending(self, token: str, *, for_update=False) -> PendingAction | None:
        return self._pending.get(token)

    # ---- 자동 추가 제외 목록 ----

    def list_excluded(self) -> list[str]:
        return sorted(self._excluded)

    def add_excluded(self, key: str) -> None:
        with self.lock:
            self._excluded.add(key)

    def remove_excluded(self, key: str) -> bool:
        with self.lock:
            if key in self._excluded:
                self._excluded.remove(key)
                return True
            return False


from shared.database import enabled

if enabled():
    from .db_repository import PostgresShoppingRepository
    repository = PostgresShoppingRepository()
else:
    repository = InMemoryShoppingRepository()
