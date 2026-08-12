"""Cloud115 Telegram-bot feature: UI composition helpers.

This layer holds helpers that primarily build TgOutMessage text/keyboard.
Currently we keep stable import paths via thin delegates to the live modules.
"""

from __future__ import annotations

from importlib import import_module
from typing import List, Optional


def _dir_browser_module():
    return import_module("tg_bot.features.cloud115.dir_browser")


def _offdir_picker_module():
    return import_module("tg_bot.features.cloud115.offdir_picker")


async def _start_dir_browser(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    return await _dir_browser_module()._start_dir_browser(chat_id, user_id, edit_message_id=edit_message_id)


async def start_offdir_picker(
    chat_id: int,
    user_id: int,
    urls: List[str],
    *,
    edit_message_id: Optional[int] = None,
) -> Optional[int]:
    return await _offdir_picker_module().start_offdir_picker(
        chat_id,
        user_id,
        urls,
        edit_message_id=edit_message_id,
    )


__all__ = [
    "_start_dir_browser",
    "start_offdir_picker",
]
