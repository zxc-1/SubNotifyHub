"""Compat facade for Cloud115 offline submit.

The implementation was moved to :mod:`tg_bot.features.cloud115.offline_submit_usecase`
so this module stays small and stable.

Public surface:
- handle_cloud115_offline
- handle_cloud115_offline_result
- _extract_title_from_resp (used by duplicate-confirm callbacks)
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    COPY_CB_PREFIX = ""

    async def handle_cloud115_offline(*args, **kwargs): ...

    async def handle_cloud115_offline_result(*args, **kwargs): ...

    def _extract_title_from_resp(*args, **kwargs): ...


_RESP_EXPORTS = {
    "_extract_title_from_resp",
}

_USECASE_EXPORTS = {
    "COPY_CB_PREFIX",
    "handle_cloud115_offline",
    "handle_cloud115_offline_result",
}

__all__ = [
    "handle_cloud115_offline",
    "handle_cloud115_offline_result",
    "_extract_title_from_resp",
    "COPY_CB_PREFIX",
]


def _resp_module():
    return import_module("tg_bot.features.cloud115.offline_submit_resp")


def _usecase_module():
    return import_module("tg_bot.features.cloud115.offline_submit_usecase")


def __getattr__(name: str):
    if name in _RESP_EXPORTS:
        return _resp_module().extract_title_from_resp
    if name in _USECASE_EXPORTS:
        return getattr(_usecase_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
