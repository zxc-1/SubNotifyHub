from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    HTTP_OTHER_CB_PREFIX = ""


def _http_other_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.HTTP_OTHER)


__all__ = ["HTTP_OTHER_CB_PREFIX"]


def __getattr__(name: str):
    if name == "HTTP_OTHER_CB_PREFIX":
        return _http_other_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
