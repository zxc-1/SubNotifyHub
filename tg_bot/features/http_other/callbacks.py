"""HttpOther feature: callback handlers."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

__all__ = ["HTTP_OTHER_CB_PREFIX", "process_http_other_callback"]

if TYPE_CHECKING:
    HTTP_OTHER_CB_PREFIX = ""
    process_http_other_callback = None


def _usecase_module():
    return import_module("tg_bot.features.http_other.http_other_usecase")


def __getattr__(name: str):
    if name in __all__:
        return getattr(_usecase_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
