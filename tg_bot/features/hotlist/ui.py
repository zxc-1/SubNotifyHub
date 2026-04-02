"""Douban hotlist feature: backwards-compatible UI facade.

Historically, the whole hotlist UI (rendering, keyboards, formatting, snapshot
conversion, and callback routing) lived in this single module.

To make the codebase testable and maintainable, it has been split into:

- ui_router_flow.py (callback router / orchestration)
- ui_pages.py      (page-level rendering; Telegram I/O)
- ui_keyboard.py   (keyboard builders; pure)
- ui_format.py     (text + rule flags formatting; pure)
- snapshot.py      (snapshot -> model conversion; pure)

This file keeps the original import paths stable.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tg_bot.features.hotlist.snapshot import _items_from_snapshot, items_from_snapshot
    from tg_bot.features.hotlist.ui_format import (
        _fmt_rating,
        _hotlist_item_icon,
        _mk_a,
        _read_flags,
        _render_hotlist_sub_receipt_text,
    )
    from tg_bot.features.hotlist.ui_keyboard import _build_keyboard
    from tg_bot.features.hotlist.ui_pages import (
        _owner_chat_id,
        _render_hotlist_panel_in_message,
        _render_rules_panel_in_message,
        is_douban_hotlist_url,
        show_hotlist_add_help,
        show_hotlist_builtins_menu,
        show_hotlist_config_page,
        show_hotlist_menu,
        show_hotlist_preview,
        show_hotlist_root,
        show_hotlist_rules_hint,
    )
    from tg_bot.features.hotlist.ui_router_flow import handle_hotlist_callback

_SNAPSHOT_EXPORTS = {
    "_items_from_snapshot",
    "items_from_snapshot",
}

_FORMAT_EXPORTS = {
    "_fmt_rating",
    "_hotlist_item_icon",
    "_mk_a",
    "_read_flags",
    "_render_hotlist_sub_receipt_text",
}

_FLOW_EXPORTS = {
    "handle_hotlist_callback",
}

_KEYBOARD_EXPORTS = {
    "_build_keyboard",
}

_PAGE_EXPORTS = {
    "_owner_chat_id",
    "_render_hotlist_panel_in_message",
    "_render_rules_panel_in_message",
    "is_douban_hotlist_url",
    "show_hotlist_add_help",
    "show_hotlist_builtins_menu",
    "show_hotlist_config_page",
    "show_hotlist_menu",
    "show_hotlist_preview",
    "show_hotlist_root",
    "show_hotlist_rules_hint",
}

__all__ = [
    "handle_hotlist_callback",
    "show_hotlist_root",
    "show_hotlist_preview",
    "show_hotlist_menu",
    "show_hotlist_builtins_menu",
    "show_hotlist_add_help",
    "show_hotlist_config_page",
    "show_hotlist_rules_hint",
    "is_douban_hotlist_url",
    "_owner_chat_id",
    "_render_hotlist_panel_in_message",
    "_render_rules_panel_in_message",
    "_build_keyboard",
    "_mk_a",
    "_fmt_rating",
    "_hotlist_item_icon",
    "_render_hotlist_sub_receipt_text",
    "_read_flags",
    "items_from_snapshot",
    "_items_from_snapshot",
]


def _snapshot_module():
    return import_module("tg_bot.features.hotlist.snapshot")


def _ui_format_module():
    return import_module("tg_bot.features.hotlist.ui_format")


def _ui_router_flow_module():
    return import_module("tg_bot.features.hotlist.ui_router_flow")


def _ui_keyboard_module():
    return import_module("tg_bot.features.hotlist.ui_keyboard")


def _ui_pages_module():
    return import_module("tg_bot.features.hotlist.ui_pages")


def __getattr__(name: str):
    if name in _SNAPSHOT_EXPORTS:
        return getattr(_snapshot_module(), name)
    if name in _FORMAT_EXPORTS:
        return getattr(_ui_format_module(), name)
    if name in _FLOW_EXPORTS:
        return getattr(_ui_router_flow_module(), name)
    if name in _KEYBOARD_EXPORTS:
        return getattr(_ui_keyboard_module(), name)
    if name in _PAGE_EXPORTS:
        return getattr(_ui_pages_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
