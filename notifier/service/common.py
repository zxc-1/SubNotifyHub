from __future__ import annotations

from settings.runtime import get_settings


def cur_settings():
    """Return current Settings singleton (reload_settings updates it in-place)."""
    return get_settings()
