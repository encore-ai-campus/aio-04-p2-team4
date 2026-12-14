"""Receipt store names for display; no changes to stored purchases or totals."""

def store_name(raw=None, label=None):
    return next((value.strip() for value in (raw, label) if value and value.strip()), '')


def shopping_activity_label(store):
    return f'{store}에서 장을 봤어요' if store else '영수증으로 장을 봤어요'


def expenses_with_receipt_stores(records):
    ids=list({record.receipt_id for record in records if record.receipt_id is not None})
    if not ids:
        return records
    from .repository import repository
    stores=repository.store_names(ids)
    return [record.model_copy(update={'site':stores[record.receipt_id]})
            if record.receipt_id in stores else record for record in records]
