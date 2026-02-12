from __future__ import annotations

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

from .commands import (
    handle_cmd_hotlist,
    handle_cmd_hotlist_builtin,
    handle_cmd_hotlist_add,
    handle_cmd_hotlist_del,
    handle_cmd_hotlist_ignores,
    handle_cmd_hotlist_ignore,
    handle_cmd_hotlist_unignore,
    handle_cmd_hotlist_subs,
)

from .ui import (
    is_douban_hotlist_url,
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
    "is_douban_hotlist_url",
]
