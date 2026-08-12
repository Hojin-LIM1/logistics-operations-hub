import hashlib
import json
from collections.abc import Mapping, Sequence
from decimal import Decimal


def stable_request_hash(payload: Mapping | Sequence) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _json_default(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Unsupported value for request hashing: {type(value)!r}")
