from __future__ import annotations

"""Douban hotlist feature: backwards-compatible UI facade.

Historically, the whole hotlist UI (rendering, keyboards, formatting, snapshot
conversion, and callback routing) lived in this single module.

To make the codebase testable and maintainable, it has been split into:

- ui_handlers.py   (callback router / orchestration)
- ui_pages.py      (page-level rendering; Telegram I/O)
- ui_keyboard.py   (keyboard builders; pure)
- ui_format.py     (text + rule flags formatting; pure)
- snapshot.py      (snapshot -> model conversion; pure)

This file keeps the original import paths stable.
"""

# Router
from .ui_handlers import handle_hotlist_callback

# Pages
from .ui_pages import (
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

# Keyboards + pure helpers (kept for compatibility; external callers should
# generally use page-level functions instead).
from .ui_keyboard import _build_keyboard
from .ui_format import (
    _fmt_rating,
    _hotlist_item_icon,
    _mk_a,
    _read_flags,
    _render_hotlist_sub_receipt_text,
)
from .snapshot import _items_from_snapshot, items_from_snapshot


__all__ = [
    # router
    "handle_hotlist_callback",
    # pages
    "show_hotlist_root",
    "show_hotlist_preview",
    "show_hotlist_menu",
    "show_hotlist_builtins_menu",
    "show_hotlist_add_help",
    "show_hotlist_config_page",
    "show_hotlist_rules_hint",
    "is_douban_hotlist_url",
    # internal / legacy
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
