"""Compatibility facade for http_other.

The implementation has been split into:
- http_other_usecase.py (orchestration)
- http_other_parse.py (pure helpers)
- http_other_ui.py (keyboards)
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    HTTP_OTHER_CB_PREFIX = ""
    _H_SCOPE = ""
    _H_SESSION_TTL_SEC = 0
    SESSION_MANAGER = None

    async def send_http_other_summary(*args, **kwargs): ...
    async def process_http_other_callback(*args, **kwargs): ...
    def _build_preview_keyboard(*args, **kwargs): ...


def _usecase_module():
    return import_module("tg_bot.features.http_other.http_other_usecase")


def _ui_module():
    return import_module("tg_bot.features.http_other.http_other_ui")


def _session_manager():
    return import_module("tg_bot.common.session_manager").SESSION_MANAGER


__all__ = [
    "HTTP_OTHER_CB_PREFIX",
    "_H_SCOPE",
    "_H_SESSION_TTL_SEC",
    "SESSION_MANAGER",
    "_build_preview_keyboard",
    "send_http_other_summary",
    "process_http_other_callback",
]


def __getattr__(name: str):
    if name == "_build_preview_keyboard":
        return getattr(_ui_module(), name)
    if name == "SESSION_MANAGER":
        return _session_manager()
    if name in __all__:
        return getattr(_usecase_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
