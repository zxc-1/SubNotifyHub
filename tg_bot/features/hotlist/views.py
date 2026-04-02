"""Douban hotlist feature: UI composition helpers."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tg_bot.features.hotlist.ui_pages import is_douban_hotlist_url, show_hotlist_preview

__all__ = ["is_douban_hotlist_url", "show_hotlist_preview"]


def _ui_pages_module():
    return import_module("tg_bot.features.hotlist.ui_pages")


def __getattr__(name: str):
    if name in __all__:
        return getattr(_ui_pages_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
