"""MediaHelp feature: service entrypoint (thin facade).

Keep stable imports for other packages.
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .ui import kb_back_to_link as kb_back_to_link

    __all__: list[str] = []


def _handlers_module() -> ModuleType:
    return import_module("tg_bot.features.mediahelp.handlers")


def _ui_module() -> ModuleType:
    return import_module("tg_bot.features.mediahelp.ui")


def _handler_exports() -> list[str]:
    handler_all = getattr(_handlers_module(), "__all__", None)
    if handler_all is not None:
        return [str(name) for name in handler_all if str(name)]
    return [name for name in dir(_handlers_module()) if not name.startswith("_")]


if not TYPE_CHECKING:
    __all__ = [*_handler_exports(), "kb_back_to_link"]


def __getattr__(name: str):
    if name == "kb_back_to_link":
        return _ui_module().kb_back_to_link

    if name in _handler_exports():
        return getattr(_handlers_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
