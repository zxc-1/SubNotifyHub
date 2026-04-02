"""Douban hotlist feature: service layer (orchestration/business rules).

We intentionally keep this file minimal for now to avoid behavior changes.
Core logic currently lives in:
- tg_bot/features/hotlist/commands.py (command parsing + storage ops)
- tg_bot/features/hotlist/ui.py (preview rendering + callback routing)

New code should prefer importing entrypoints from:
- tg_bot.features.hotlist.handlers
- tg_bot.features.hotlist.callbacks
- tg_bot.features.hotlist.views
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tg_bot.features.hotlist.commands import (
        handle_cmd_hotlist,
        handle_cmd_hotlist_add,
        handle_cmd_hotlist_builtin,
        handle_cmd_hotlist_del,
        handle_cmd_hotlist_ignore,
        handle_cmd_hotlist_ignores,
        handle_cmd_hotlist_subs,
        handle_cmd_hotlist_unignore,
    )
    from tg_bot.features.hotlist.ui_pages import is_douban_hotlist_url

_COMMAND_EXPORTS = {
    "handle_cmd_hotlist",
    "handle_cmd_hotlist_builtin",
    "handle_cmd_hotlist_add",
    "handle_cmd_hotlist_del",
    "handle_cmd_hotlist_ignores",
    "handle_cmd_hotlist_ignore",
    "handle_cmd_hotlist_unignore",
    "handle_cmd_hotlist_subs",
}

_UI_EXPORTS = {
    "is_douban_hotlist_url",
}

__all__ = [
    "handle_cmd_hotlist",
    "handle_cmd_hotlist_builtin",
    "handle_cmd_hotlist_add",
    "handle_cmd_hotlist_del",
    "handle_cmd_hotlist_ignores",
    "handle_cmd_hotlist_ignore",
    "handle_cmd_hotlist_unignore",
    "handle_cmd_hotlist_subs",
    "is_douban_hotlist_url",
]


def _commands_module():
    return import_module("tg_bot.features.hotlist.commands")


def _ui_pages_module():
    return import_module("tg_bot.features.hotlist.ui_pages")


def __getattr__(name: str):
    if name in _COMMAND_EXPORTS:
        return getattr(_commands_module(), name)
    if name in _UI_EXPORTS:
        return getattr(_ui_pages_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
