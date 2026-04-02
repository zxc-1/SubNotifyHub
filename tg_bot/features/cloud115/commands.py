"""Cloud115 small command handlers.

Refactored out of `tg_bot/cloud115_flow_part3.py`.
"""

from __future__ import annotations

from importlib import import_module


def _dir_browser_module():
    return import_module("tg_bot.features.cloud115.dir_browser")


def _queue_module():
    return import_module("tg_bot.features.cloud115.queue")


async def _handle_cmd_dir(chat_id: int, user_id: int) -> None:
    return await _dir_browser_module()._start_dir_browser(chat_id, user_id, edit_message_id=None)


async def _handle_cmd_queue(chat_id: int) -> None:
    return await _queue_module().show_queue_overview(chat_id)
