"""Douban hotlist feature: command handlers."""

from __future__ import annotations

from .commands import (
    handle_cmd_hotlist,
    handle_cmd_hotlist_add,
    handle_cmd_hotlist_builtin,
    handle_cmd_hotlist_del,
    handle_cmd_hotlist_ignore,
    handle_cmd_hotlist_ignores,
    handle_cmd_hotlist_subs,
    handle_cmd_hotlist_unignore,
)

__all__ = [
    "handle_cmd_hotlist",
    "handle_cmd_hotlist_builtin",
    "handle_cmd_hotlist_add",
    "handle_cmd_hotlist_del",
    "handle_cmd_hotlist_ignores",
    "handle_cmd_hotlist_ignore",
    "handle_cmd_hotlist_unignore",
    "handle_cmd_hotlist_subs",
]
