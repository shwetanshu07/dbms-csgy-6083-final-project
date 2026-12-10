"""Append-only audit log writes (docs/01 B8, docs/02 D4 GSC_AUDIT_LOG).

The audit row is written in the SAME transaction as the change it describes, so either
both are saved or neither is. MySQL grants make GSC_AUDIT_LOG insert-only for the website.
Never log credentials, tokens, financial credentials or unnecessary personal data.
"""

import json
import re
from typing import Any

from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection

from .db import insert

# Any key containing one of these words is removed before saving.
_DENIED_KEY_PARTS = ("password", "token", "secret", "card", "cvv", "iban", "account_number", "api_key")
_KEY_PART = re.compile(r"[A-Za-z0-9_]+")


def entity_key(**parts: Any) -> str:
    """Encode a (composite) key unambiguously, in the given order: trip=101;group=3."""
    if not parts:
        raise ValueError("entity_key needs at least one part.")
    encoded = []
    for name, value in parts.items():
        text = str(value)
        if not _KEY_PART.fullmatch(text):
            raise ValueError(f"Unsafe entity key value for {name!r}: {text!r}")
        encoded.append(f"{name}={text}")
    return ";".join(encoded)


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _scrub(v)
            for k, v in value.items()
            if not any(part in str(k).lower() for part in _DENIED_KEY_PARTS)
        }
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    return value


def _to_json(values: dict[str, Any] | None) -> str | None:
    if values is None:
        return None
    return json.dumps(_scrub(values), cls=DjangoJSONEncoder, sort_keys=True)


def write_audit(
    *,
    actor_id: int | None,
    action_type: str,
    entity_type: str,
    entity_key: str,
    old: dict[str, Any] | None = None,
    new: dict[str, Any] | None = None,
) -> int:
    """Insert one audit row inside the caller's transaction; return its AUDIT_ID.

    ``actor_id`` is the authenticated user's id taken from the session (never from request
    data), or None only for system actions.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("write_audit must run inside the transaction it describes.")
    return insert(
        "INSERT INTO GSC_AUDIT_LOG "
        "(ACTOR_USER_ID, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY, OLD_VALUES, NEW_VALUES, CREATED_AT) "
        "VALUES (%s, %s, %s, %s, %s, %s, UTC_TIMESTAMP(6))",
        [actor_id, action_type, entity_type, entity_key, _to_json(old), _to_json(new)],
    )
