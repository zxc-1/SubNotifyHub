"""Douban hotlist feature: callback router compatibility facade."""

from __future__ import annotations

from importlib import import_module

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

__all__ = sorted(_FLOW_EXPORTS)


def _ui_router_flow_module():
    return import_module("tg_bot.features.hotlist.ui_router_flow")


def __getattr__(name: str):
    if name in _FLOW_EXPORTS:
        return getattr(_ui_router_flow_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
