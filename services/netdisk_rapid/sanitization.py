from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
_BEARER_RE = re.compile(r"\bBearer\s+([^\s,;\"']+)", re.IGNORECASE)
_COOKIE_RE = re.compile(r"\bCookie\s*[:=]\s*([^\"'\n\r]+)", re.IGNORECASE)
_TOKEN_ASSIGN_RE = re.compile(r"(?i)\b(access_token|refresh_token|token|cookie)=([^&\s,;]+)")


def redact_sensitive_text(value: object, *, extra_secrets: Iterable[str] = ()) -> str:
    text = str(value)
    for secret in extra_secrets:
        if secret:
            text = text.replace(secret, "[REDACTED_SECRET]")
    text = _URL_RE.sub("[REDACTED_URL]", text)
    text = _BEARER_RE.sub("Bearer [REDACTED_TOKEN]", text)
    text = _COOKIE_RE.sub("Cookie=[REDACTED_COOKIE]", text)
    return _TOKEN_ASSIGN_RE.sub(lambda match: f"{match.group(1)}=[REDACTED_TOKEN]", text)


def sanitize_mapping(value: dict[str, Any], *, extra_secrets: Iterable[str] = ()) -> dict[str, Any]:
    return {str(key): _sanitize_value(item, extra_secrets=extra_secrets) for key, item in value.items()}


def _sanitize_value(value: Any, *, extra_secrets: Iterable[str]) -> Any:
    if isinstance(value, str):
        return redact_sensitive_text(value, extra_secrets=extra_secrets)
    if isinstance(value, dict):
        return sanitize_mapping(value, extra_secrets=extra_secrets)
    if isinstance(value, list | tuple):
        return [_sanitize_value(item, extra_secrets=extra_secrets) for item in value]
    return value
