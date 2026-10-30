from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from typing import Any


def mask_sensitive(value: Any, show_chars: int = 4) -> str:
    """Mask sensitive values, showing only first and last N characters.

    Examples:
      - long:  "abcd....wxyz" -> "abcd****wxyz"
      - short: length <= 8 -> "****"
      - empty -> ""
    """
    if value is None:
        return ""
    if isinstance(value, Mapping | Sequence | Set) and not isinstance(value, str | bytes | bytearray):
        return "****"
    # Trim leading/trailing whitespace so callers don't accidentally leak
    # formatting spaces in masked values. Treat whitespace-only as empty.
    s = str(value).strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    n = max(1, int(show_chars or 4))
    if len(s) <= n * 2:
        return s[:1] + "****"
    return f"{s[:n]}****{s[-n:]}"


def mask_fully(value: Any) -> str:
    """整串遮挡（账号密码用）：已设置返回 "****"，未设置或只有空白返回 ""，不透露任何字符和长度。"""
    if value is None or not str(value).strip():
        return ""
    return "****"
