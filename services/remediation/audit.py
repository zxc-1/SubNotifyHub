"""Redacted structured audit events for remediation operations."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from typing import Any

from .rollout import RemediationRollout

_audit_logger = logging.getLogger("subnotifyhub.remediation")
_REDACT_KEYS = {
    "cookie",
    "token",
    "authorization",
    "magnet",
    "playback_url",
    "url",
    "password",
    "secret",
}


def _redact(value: Any, *, key: str = "") -> Any:
    normalized = key.strip().lower()
    if normalized in _REDACT_KEYS or any(part in normalized for part in ("secret", "password", "token")):
        return "[redacted]"
    if isinstance(value, dict):
        return {str(child_key): _redact(child_value, key=str(child_key)) for child_key, child_value in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(item, key=key) for item in value]
    if isinstance(value, str) and "://" in value and "?" in value:
        return "[redacted-url]"
    return value


def audit_event(event: str, *, release_id: str, flags: RemediationRollout, **fields: Any) -> None:
    payload: dict[str, Any] = {
        "event": str(event),
        "release_id": str(release_id),
        "flags": asdict(flags),
    }
    payload.update({str(key): _redact(value, key=str(key)) for key, value in fields.items()})
    _audit_logger.info(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str))
