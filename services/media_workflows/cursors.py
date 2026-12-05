"""Opaque keyset cursors bound to the query that issued them."""

import base64
import binascii
import hashlib
import json

from domain.media_workflows.errors import MediaWorkflowError

_MAX_CURSOR = 2048


def _scope_digest(scope: list) -> str:
    return hashlib.sha256(json.dumps(scope, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def encode_cursor(scope: list, position: list) -> str:
    """``position`` is the sort key of the last row returned; the next page starts after it."""
    raw = json.dumps([_scope_digest(scope), position], ensure_ascii=False, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None, scope: list, size: int) -> list | None:
    """Return the saved sort key, or reject a cursor issued for another query or damaged in transit."""
    if cursor is None:
        return None
    try:
        if not cursor or len(cursor) > _MAX_CURSOR:
            raise ValueError
        digest, position = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if (
            digest != _scope_digest(scope)
            or not isinstance(position, list)
            or len(position) != size
            or not all(type(value) in (str, int) for value in position)
        ):
            raise ValueError
    except (ValueError, TypeError, UnicodeError, binascii.Error):
        raise MediaWorkflowError("VALIDATION_ERROR", "分页游标与查询条件不一致，请从第一页重新读取", details={"field": "cursor"}) from None
    return position
