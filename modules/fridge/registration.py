"""Optional idempotency for direct registration; no schema or response changes."""
import hashlib
import json

from shared.database import current_fridge, current_user_id


def register(storage, payloads, key, *, single=False):
    if key is None:
        return storage.create(payloads[0]) if single else storage.create_many(payloads)
    # Pydantic already strips names, validates quantities and supplies defaults.
    # Include endpoint shape and authenticated scope, never client-supplied IDs.
    document={'version':1,'mode':'single' if single else 'batch',
        'user':str(current_user_id()),'fridge':str(current_fridge()),
        'items':[item.model_dump(mode='json') for item in payloads]}
    canonical=json.dumps(document,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    signature='fridge-register-v1:'+hashlib.sha256(canonical.encode()).hexdigest()
    result=storage.register_once(payloads,key,signature)
    return result[0] if single else result
