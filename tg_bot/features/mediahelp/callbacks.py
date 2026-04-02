"""MediaHelp feature: callback handlers."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

__all__ = ["process_menu_callback"]

if TYPE_CHECKING:
    process_menu_callback = None


def _handlers_module():
    return import_module("tg_bot.features.mediahelp.handlers")


def __getattr__(name: str):
    if name in __all__:
        return getattr(_handlers_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
