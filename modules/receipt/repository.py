"""영수증 저장소.

DB가 정해지기 전까지 메모리에 저장합니다(서버 재시작 시 초기화). DB가 정해지면 이 클래스만 같은 메서드로 교체합니다.
- 영수증·줄, 원본 이미지 바이트
- 처리한 요청 ID (확정·정정 중복 방지)
- 상품명 학습: 원문 키 → 사용자가 확정한 표준 품목명·브랜드·연결 품목·냉장고 카테고리
"""
from datetime import datetime
from threading import RLock
from typing import Any

from .schemas import Receipt


class InMemoryReceiptRepository:
    def __init__(self) -> None:
        self.lock = RLock()
        self._receipts: dict[int, Receipt] = {}
        self._images: dict[int, tuple[bytes, str]] = {}
        self._requests: dict[str, Any] = {}
        self._learned: dict[str, dict[str, Any]] = {}
        self._next_id = 1
        self._next_line_id = 1

    # ---- 영수증 ----

    def new_id(self) -> int:
        with self.lock:
            value = self._next_id
            self._next_id += 1
            return value

    def new_line_id(self) -> int:
        with self.lock:
            value = self._next_line_id
            self._next_line_id += 1
            return value

    def all(self) -> list[Receipt]:
        with self.lock:
            return sorted(self._receipts.values(), key=lambda r: r.id, reverse=True)

    def get(self, receipt_id: int) -> Receipt | None:
        return self._receipts.get(receipt_id)

    def store_names(self, receipt_ids: list[int]) -> dict[int, str]:
        with self.lock:
            return {rid: name for rid in receipt_ids if (receipt := self._receipts.get(rid))
                    if (name := next((value.strip() for value in (receipt.store_raw, receipt.store_label)
                                      if value and value.strip()), ''))}

    def save(self, receipt: Receipt) -> Receipt:
        with self.lock:
            receipt = receipt.model_copy(update={"updated_at": datetime.now()})
            self._receipts[receipt.id] = receipt
            return receipt

    def delete(self, receipt_id: int) -> None:
        with self.lock:
            self._receipts.pop(receipt_id, None)
            self._images.pop(receipt_id, None)

    def find_by_image(self, sha256: str) -> list[Receipt]:
        with self.lock:
            return [r for r in self._receipts.values() if r.image_sha256 == sha256]

    # ---- 이미지 ----

    def save_image(self, receipt_id: int, data: bytes, content_type: str) -> None:
        with self.lock:
            self._images[receipt_id] = (data, content_type)

    def get_image(self, receipt_id: int) -> tuple[bytes, str] | None:
        return self._images.get(receipt_id)

    # ---- 중복 요청 ----

    def get_request(self, key: str) -> Any | None:
        return self._requests.get(key)

    def save_request(self, key: str, value: Any) -> None:
        with self.lock:
            self._requests[key] = value

    # ---- 상품명 학습 ----

    def get_learned_many(self, keys: list[str]) -> dict[str, dict[str, Any]]:
        return {key: learned for key in keys if (learned := self.get_learned(key)) is not None}

    def get_learned(self, key: str) -> dict[str, Any] | None:
        return self._learned.get(key)

    def save_learned(self, key: str, value: dict[str, Any]) -> None:
        with self.lock:
            self._learned[key] = value


from shared.database import enabled

if enabled():
    from .db_repository import PostgresReceiptRepository
    repository = PostgresReceiptRepository()
else:
    repository = InMemoryReceiptRepository()
