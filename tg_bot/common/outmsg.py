"""Unified Telegram output message model.

P0-2 goal: tg_bot flows should not mix `str` and `dict` as outputs.
All outward-facing handlers return `TgOutMessage` (or `list[TgOutMessage]`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class TgOutMessage:
    """A single Telegram message.

    - text: message body (markdown/plain; we keep existing behavior)
    - reply_markup: optional inline keyboard dict compatible with Telegram Bot API
    """

    text: str
    reply_markup: Optional[Dict[str, Any]] = None

    @staticmethod
    def plain(text: str) -> "TgOutMessage":
        return TgOutMessage(text=str(text or ""), reply_markup=None)


def user_error_text(action: str, exc: Optional[BaseException] = None) -> str:
    """Build a redacted, actionable failure message for end users (M6).

    The raw exception is intentionally NOT interpolated: connection strings,
    internal paths and stack detail must only go to logs (biz.warn/fail with
    exc_info=True). The user gets a generic, retry-oriented message instead.

    `exc` is accepted so call sites can pass the caught exception for symmetry,
    but it is never rendered into the returned text.
    """
    del exc  # never rendered to the user; log it at the call site instead
    label = str(action or "操作").strip() or "操作"
    return f"❌ {label}失败，请稍后重试（已记录日志）"
