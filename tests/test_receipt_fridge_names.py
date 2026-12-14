"""Receipt handoff keeps product identity separate from recipe ingredients."""
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import Mock
from types import SimpleNamespace
from uuid import uuid4

import pytest

from modules.receipt import fridge_names
from modules.receipt.repository import InMemoryReceiptRepository
from modules.receipt.schemas import Receipt, ReceiptLine, ReceiptStatus, ReceiptSource, Storage, FridgeStatus
from modules.receipt.service import ReceiptService, ReceiptError
from modules.fridge.schemas import FridgeItemCreate, FridgeItemUpdate
from modules.fridge.store import DbStore


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr('shared.database.enabled', lambda: False)
    dictionary = {'두부': '두부', '콩나물': '콩나물', '우유': '우유', '계란': '달걀', '달걀': '달걀'}
    monkeypatch.setattr(fridge_names, 'canonical_names', lambda names: {n.strip(): dictionary[n.strip()] for n in names if n.strip() in dictionary})
    repo = InMemoryReceiptRepository()
    svc = ReceiptService(repo)
    return svc


def receipt(service, *pairs, recognizer='gemini-vision'):
    lines = [ReceiptLine(id=i, raw_name=product, standard_name=standard, standard_name_auto=True,
                         fridge_name=product, fridge_qty=1, fridge_unit='개', fridge_storage=Storage('냉장'),
                         quantity=1, unit='개', line_amount=1000)
             for i, (product, standard) in enumerate(pairs, 1)]
    value = Receipt(id=1, status=ReceiptStatus.confirmed, source=ReceiptSource.upload,
                    purchased_on=date.today(), created_at=datetime.now(), updated_at=datetime.now(),
                    recognizer=recognizer, lines=lines, paid_total=1000, payment_expense_id=99)
    service.repo.save(value)
    return value


@pytest.mark.parametrize('product,standard', [('풀무원 두부', '두부'), ('초당콩나물', '콩나물'), ('서울목장신선우유', '우유'), ('브랜드 계란', '계란')])
def test_products_sent_with_validated_canonical_name(service, monkeypatch, product, standard):
    value = receipt(service, (product, standard))
    handoff = Mock(return_value=FridgeStatus.sent)
    monkeypatch.setattr('modules.receipt.service.send_to_fridge', handoff)
    result = service.send_fridge(1, [1])
    sent = handoff.call_args.args[0][0]
    assert sent.display_name == product
    assert sent.ingredient_name == ('달걀' if standard == '계란' else standard)
    assert result.payment_expense_id == value.payment_expense_id
    assert result.lines[0].raw_name == product
    assert result.lines[0].standard_name == standard
    assert result.lines[0].fridge_status is FridgeStatus.sent
    service.send_fridge(1, [1])
    assert handoff.call_count == 1  # no duplicate inventory on retry


def test_unknown_blocks_entire_batch_before_any_inventory_write(service, monkeypatch):
    receipt(service, ('초당콩나물', '콩나물'), ('미확인상품', '미확인'))
    send = Mock()
    monkeypatch.setattr('modules.receipt.service.send_to_fridge', send)
    with pytest.raises(ReceiptError, match='추천용 재료'):
        service.send_fridge(1, [1, 2])
    send.assert_not_called()
    assert service.get(1).lines[0].fridge_status is FridgeStatus.not_selected


def test_uncertain_product_requires_explicit_validated_selection(service, monkeypatch):
    value = receipt(service, ('우유크림빵', '우유'), recognizer='easyocr')
    assert service._fridge_ingredient_choices(value) == {}
    send = Mock(return_value=FridgeStatus.sent)
    monkeypatch.setattr('modules.receipt.service.send_to_fridge', send)
    with pytest.raises(ReceiptError):
        service.send_fridge(1, [1], ingredient_names={1: '없는 재료'})
    send.assert_not_called()
    service.send_fridge(1, [1], ingredient_names={1: ' 계란 '})
    assert send.call_args.args[0][0].ingredient_name == '달걀'
    assert service._fridge_ingredient_choices(service.get(1)) == {1: '달걀'}
    service._learn(service.get(1))
    assert service._fridge_ingredient_choices(service.get(1)) == {1: '달걀'}


def test_conflicting_exact_name_and_extraction_need_confirmation(service):
    value = receipt(service, ('콩나물', '우유'))
    assert service._fridge_ingredient_choices(value) == {}


def test_receipt_view_only_flags_uncertain_products_after_purchase(service, monkeypatch):
    receipt(service, ('초당콩나물', '콩나물'), ('미확인상품', '미확인'))
    monkeypatch.setattr('modules.receipt.service.shopping_service.list_items', lambda: SimpleNamespace(items=[]))
    view = service.view(1)
    assert view.lines[0].fridge_ingredient_name == '콩나물'
    assert not view.lines[0].fridge_ingredient_needs_check
    assert view.lines[1].fridge_ingredient_needs_check
    assert view.receipt.payment_expense_id == 99
    draft = service.get(1).model_copy(update={'status': ReceiptStatus.draft})
    service.repo.save(draft)
    monkeypatch.setattr(service, '_auto_links', lambda value, items: value)
    monkeypatch.setattr(service, '_problems', lambda *args: [])
    assert all(not line.fridge_ingredient_needs_check for line in service.view(1).lines)


def test_excluding_unknown_still_allows_known_product(service, monkeypatch):
    receipt(service, ('초당콩나물', '콩나물'), ('미확인상품', None))
    send = Mock(return_value=FridgeStatus.sent)
    monkeypatch.setattr('modules.receipt.service.send_to_fridge', send)
    service.send_fridge(1, [1])
    assert len(send.call_args.args[0]) == 1


def test_db_store_separates_names_and_preserves_mapping_on_edit(monkeypatch):
    row = dict(id=uuid4(), name='콩나물', display_name='초당콩나물', amount=1, unit='봉',
               expiry=None, notes=None, storage_method='냉장보관')
    conn = Mock()
    conn.execute.return_value.fetchone.return_value = row
    @contextmanager
    def fake_conn(self):
        yield conn, str(uuid4())
    monkeypatch.setattr(DbStore, '_conn', fake_conn)
    monkeypatch.setattr('modules.fridge.store.current_user_id',lambda:uuid4())
    store = DbStore()
    item = store.create(FridgeItemCreate(name='초당콩나물', ingredient_name='콩나물', amount=1, unit='봉'))
    assert item.name == '초당콩나물' and item.ingredient_name == '콩나물'
    params = next(call.args[1] for call in conn.execute.call_args_list
                  if call.args[0].startswith('insert into aimeal_home.inventory'))
    assert params[1:3] == ('콩나물', '초당콩나물')
    store.update(item.id, FridgeItemUpdate(name='남은 초당콩나물', amount=2, expires_on=None))
    statement, params = conn.execute.call_args.args
    assert 'ELSE name END' in statement  # a display rename cannot replace a verified ingredient
    assert params[:4] == (Decimal('2.0'), None, '남은 초당콩나물', '남은 초당콩나물')
    assert DbStore._item(dict(row, display_name=None)).name == '콩나물'


def test_canonical_lookup_uses_unique_dictionary_id(monkeypatch):
    conn = Mock()
    conn.execute.return_value.fetchall.return_value = [{'input_name': '계란', 'name': '달걀'}]
    @contextmanager
    def fake_connection():
        yield conn
    # Test the real resolver (the service fixture is deliberately not used).
    monkeypatch.setattr(fridge_names, 'enabled', lambda: True)
    monkeypatch.setattr(fridge_names, 'pooled', fake_connection)
    assert fridge_names.canonical_names([' 계란 ', '계란']) == {'계란': '달걀'}
    query, params = conn.execute.call_args.args
    assert 'count(DISTINCT l.ingredient_id) = 1' in query
    assert params == (['계란'], ['계란'])


def test_fridge_list_keeps_existing_home_view_connection_under_login_scope(monkeypatch):
    """The aimeal_app role has no aimeal_home access on the deployed database."""
    from shared.database import scoped
    from modules.fridge import store as storage
    uid, fid = uuid4(), uuid4()
    row = dict(id=uuid4(), name='콩나물', display_name='초당콩나물', amount=1, unit='봉',
               expiry=None, notes=None, storage_method='냉장보관')
    conn = Mock()
    conn.execute.return_value.fetchall.return_value = [row]
    @contextmanager
    def home_view_connection():
        yield conn
    monkeypatch.setattr(storage, 'pooled', home_view_connection)
    with scoped(uid, fid):
        items = DbStore().all()
    assert items[0].name == '초당콩나물'
    calls = conn.execute.call_args_list
    assert all('set local role' not in call.args[0].lower() for call in calls)
    assert calls[-1].args[1] == (str(fid),)
