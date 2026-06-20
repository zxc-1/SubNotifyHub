from __future__ import annotations

from typing import Any

HOTLIST_FEATURE_MODULE = "tg_bot.features.hotlist"


def is_feature_module_enabled(module_name: str, settings: Any) -> bool:
    """Return whether a TG feature module should be registered."""

    name = str(module_name or "").strip()
    if name == HOTLIST_FEATURE_MODULE:
        return bool(getattr(settings, "HOTLIST_ENABLED", True))
    return True
