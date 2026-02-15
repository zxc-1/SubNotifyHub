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
