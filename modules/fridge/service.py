"""냉장고 재고 차감 규칙."""

from datetime import date
from decimal import Decimal
from uuid import UUID

from .schemas import FridgeItem, StockQuantity


def plan_consumption(
    items: dict[UUID, FridgeItem], requirements: list[StockQuantity], today: date
) -> dict[UUID, Decimal] | None:
    """차감을 모두 충족할 수 있을 때만 변경할 재고 수량을 반환합니다."""
    available = sorted(
        (item for item in items.values() if item.expires_on is None or item.expires_on >= today),
        key=lambda item: item.expires_on or date.max,
    )
    changes: dict[UUID, Decimal] = {}
    for requirement in requirements:
        remaining = Decimal(str(requirement.amount))
        for item in available:
            if (item.name, item.unit) != (requirement.name, requirement.unit):
                continue
            amount = changes.get(item.id, Decimal(str(item.amount)))
            used = min(amount, remaining)
            if used:
                changes[item.id] = amount - used
                remaining -= used
            if not remaining:
                break
        if remaining:
            return None
    return changes
