"""Douban hotlist feature: callback router compatibility facade."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tg_bot.features.hotlist.ui_router_flow import (
        HotlistAction as HotlistAction,
    )
    from tg_bot.features.hotlist.ui_router_flow import (
        HotlistCallbackContext as HotlistCallbackContext,
    )
    from tg_bot.features.hotlist.ui_router_flow import (
        HotlistViewState as HotlistViewState,
    )
    from tg_bot.features.hotlist.ui_router_flow import (
        handle_hotlist_callback as handle_hotlist_callback,
    )
    from tg_bot.features.hotlist.ui_router_flow import (
        handle_receipt_toggle as handle_receipt_toggle,
    )
    from tg_bot.features.hotlist.ui_router_flow import (
        load_and_validate_hotlist_payload as load_and_validate_hotlist_payload,
    )
    from tg_bot.features.hotlist.ui_router_flow import (
        parse_hotlist_callback as parse_hotlist_callback,
    )
    from tg_bot.features.hotlist.ui_router_flow import (
        route_menu_action as route_menu_action,
    )
    from tg_bot.features.hotlist.ui_router_flow import (
        route_subscription_action as route_subscription_action,
    )

    __all__ = [
        "HotlistAction",
        "HotlistCallbackContext",
        "HotlistViewState",
        "handle_hotlist_callback",
        "handle_receipt_toggle",
        "load_and_validate_hotlist_payload",
        "parse_hotlist_callback",
        "route_menu_action",
        "route_subscription_action",
    ]

_FLOW_EXPORTS = {
    "HotlistAction",
    "HotlistCallbackContext",
    "HotlistViewState",
    "handle_hotlist_callback",
    "handle_receipt_toggle",
    "load_and_validate_hotlist_payload",
    "parse_hotlist_callback",
    "route_menu_action",
    "route_subscription_action",
}

if not TYPE_CHECKING:
    __all__ = sorted(_FLOW_EXPORTS)


def _ui_router_flow_module():
    return import_module("tg_bot.features.hotlist.ui_router_flow")


def __getattr__(name: str):
    if name in _FLOW_EXPORTS:
        return getattr(_ui_router_flow_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
