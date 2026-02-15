"""Cloud115 small command handlers.

Refactored out of `tg_bot/cloud115_flow_part3.py`.
"""

from __future__ import annotations

from .dir_browser import _start_dir_browser
from .queue import show_queue_overview


async def _handle_cmd_dir(chat_id: int, user_id: int) -> None:
    await _start_dir_browser(chat_id, user_id, edit_message_id=None)


async def _handle_cmd_queue(chat_id: int) -> None:
    await show_queue_overview(chat_id)
