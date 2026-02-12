from __future__ import annotations

"""Backward-compatible settings entrypoint for tg_bot.

Historically tg_bot imported get_settings() from tg_bot.settings.
The canonical settings singleton now lives in :mod:`settings.runtime`.
"""

from ports.settings_provider import get_settings

__all__ = ["get_settings"]
