"""Telegram UI helpers for share resolver.

These helpers are intentionally kept in the tg_bot adapter layer.
"""

from tg_bot.features.share.share_format import _format_candidate_line
from tg_bot.features.share.share_ui import _build_pick_keyboard

__all__ = ["_format_candidate_line", "_build_pick_keyboard"]
