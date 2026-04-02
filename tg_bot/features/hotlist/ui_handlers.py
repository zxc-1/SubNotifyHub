"""Compat facade for the hotlist callback router.

Historically, the hotlist callback handler lived in this module.

The implementation was moved to :mod:`tg_bot.features.hotlist.ui_router_flow`
to reduce file size while keeping the import path stable.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tg_bot.features.hotlist.ui_router_flow import handle_hotlist_callback

__all__ = ["handle_hotlist_callback"]


def _ui_router_flow_module():
    return import_module("tg_bot.features.hotlist.ui_router_flow")


def __getattr__(name: str):
    if name == "handle_hotlist_callback":
        return _ui_router_flow_module().handle_hotlist_callback
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
