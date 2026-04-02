"""MediaHelp feature: UI helpers."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    kb_back_to_link = None

__all__ = ["kb_back_to_link"]


def _ui_module():
    return import_module("tg_bot.features.mediahelp.ui")


def __getattr__(name: str):
    if name == "kb_back_to_link":
        return _ui_module().kb_back_to_link
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
