"""Compat facade for the hotlist callback router.

Historically, the hotlist callback handler lived in this module.

The implementation was moved to :mod:`tg_bot.features.hotlist.ui_router` to
reduce file size while keeping the import path stable.
"""

from __future__ import annotations

from .ui_router import handle_hotlist_callback

__all__ = ["handle_hotlist_callback"]
