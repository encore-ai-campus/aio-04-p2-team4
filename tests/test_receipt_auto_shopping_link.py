from datetime import datetime

from modules.receipt.repository import InMemoryReceiptRepository
from modules.receipt.schemas import LinkMode, Receipt, ReceiptLine, ReceiptSource, ReceiptStatus
from modules.receipt.service import ReceiptService
from modules.receipt import matcher
from modules.shopping.schemas import ItemSource, ShoppingItem


def item(item_id, name, unit="개", ingredient_name=None):
    now = datetime.now()
    return ShoppingItem(id=item_id, name=name, ingredient_name=ingredient_name, site="", planned_qty=2,
                        unit=unit, source=ItemSource.manual, created_at=now, updated_at=now)


def test_recognized_food_links_most_specific_shopping_item_and_count_unit():
    service = ReceiptService(InMemoryReceiptRepository())
    line = ReceiptLine(id=1, raw_name="부침두부 300g", standard_name="두부", quantity=2, unit="모")
    assert service._auto_link(line, [item(1, "두부"), item(2, "부침두부 300g")]) == (LinkMode.item, 2)


def test_recognized_tofu_updates_shopping_without_a_user_choice():
    service = ReceiptService(InMemoryReceiptRepository())
    now = datetime.now()
    receipt = Receipt(id=1, status=ReceiptStatus.draft, source=ReceiptSource.upload,
                      created_at=now, updated_at=now,
                      lines=[ReceiptLine(id=1, raw_name="부침두부 300g", standard_name="두부",
                                         quantity=2, unit="개")])
    linked = service._auto_links(receipt, [item(7, "두부", unit="모")]).lines[0]
    assert (linked.link_mode, linked.shopping_item_id, linked.link_qty) == (LinkMode.item, 7, 2)
    assert matcher.shopping_quantity(500, "g", "kg") == 0.5


def test_onion_bag_links_to_shopping_bundle_without_manual_selection():
    service = ReceiptService(InMemoryReceiptRepository())
    now = datetime.now()
    receipt = Receipt(id=2, status=ReceiptStatus.draft, source=ReceiptSource.upload,
                      created_at=now, updated_at=now,
                      lines=[ReceiptLine(id=2, raw_name="국산 양파 1봉", standard_name="양파",
                                         quantity=1, unit="봉")])
    linked = service._auto_links(receipt, [item(9, "양파", unit="묶음")]).lines[0]
    assert (linked.link_mode, linked.shopping_item_id, linked.link_qty) == (LinkMode.item, 9, 1)


def test_chicken_pack_chooses_specific_product_and_converts_to_piece():
    service = ReceiptService(InMemoryReceiptRepository())
    now = datetime.now()
    receipt = Receipt(id=3, status=ReceiptStatus.draft, source=ReceiptSource.upload,
                      created_at=now, updated_at=now,
                      lines=[ReceiptLine(id=3, raw_name="닭가슴살 400g", standard_name="닭가슴살",
                                         quantity=1, unit="팩")])
    linked = service._auto_links(receipt, [item(10, "닭가슴살", unit="개"),
                                          item(11, "닭가슴살 400g", unit="개")]).lines[0]
    assert (linked.link_mode, linked.shopping_item_id, linked.link_qty) == (LinkMode.item, 11, 1)


def test_count_unit_matching_is_shared_by_all_foods():
    service = ReceiptService(InMemoryReceiptRepository())
    cases = [
        ("국산 애호박 1단", "애호박", "단", "개"),
        ("서울우유 흰우유 900ml", "우유", "팩", "개"),
        ("국산 사과 4입", "사과", "입", "개"),
        ("돼지 삼겹살 600g", "삼겹살", "팩", "개"),
    ]
    for raw, name, receipt_unit, shopping_unit in cases:
        line = ReceiptLine(id=1, raw_name=raw, standard_name=name, quantity=1, unit=receipt_unit)
        linked_item = item(1, name, unit=shopping_unit)
        assert service._auto_link(line, [linked_item]) == (LinkMode.item, 1)
        assert service._auto_link_qty(line, linked_item) == 1


def test_unrecognized_ingredient_can_continue_without_link_choice():
    service = ReceiptService(InMemoryReceiptRepository())
    line = ReceiptLine(id=1, raw_name="처음 보는 식품", quantity=1, unit="개")
    assert service._auto_link(line, [item(1, "두부")]) == (LinkMode.none, None)


def test_unmatched_draft_links_when_shopping_item_is_added_later():
    service = ReceiptService(InMemoryReceiptRepository())
    now = datetime.now()
    receipt = Receipt(id=1, status=ReceiptStatus.draft, source=ReceiptSource.upload,
                      created_at=now, updated_at=now,
                      lines=[ReceiptLine(id=1, raw_name="두부", standard_name="두부", quantity=1, unit="개")])
    assert service._auto_links(receipt, []).lines[0].link_mode is LinkMode.unset
    linked = service._auto_links(receipt, [item(1, "두부")]).lines[0]
    assert (linked.link_mode, linked.shopping_item_id) == (LinkMode.item, 1)


def test_ambiguous_or_incompatible_matches_stay_unlinked():
    service = ReceiptService(InMemoryReceiptRepository())
    line = ReceiptLine(id=1, raw_name="두부", standard_name="두부", quantity=1, unit="모")
    assert service._auto_link(line, [item(1, "두부"), item(2, "두부")]) == (LinkMode.item, 1)
    assert service._auto_link(line, [item(1, "두부", unit="kg")]) == (LinkMode.none, None)
