from __future__ import annotations

from typing import Any

_TRUE_BOOL_VALUES = {"1", "true", "yes", "on"}
_FALSE_BOOL_VALUES = {"0", "false", "no", "off"}


def parse_bool_flag(value: Any, *, default: bool = False) -> bool:
    """Parse bool-like config values without treating non-empty strings as True."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    try:
        text = str(value).strip().lower()
    except (AttributeError, TypeError, ValueError):
        return default
    if not text:
        return default
    if text in _TRUE_BOOL_VALUES:
        return True
    if text in _FALSE_BOOL_VALUES:
        return False
    return bool(value) if not isinstance(value, str) else default
