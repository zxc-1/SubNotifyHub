"""Cloud115 Telegram-bot feature: handler entrypoints.

This module is the *handlers* layer in the feature layout:
- handlers: entrypoints invoked from dispatcher/commands
- callbacks: callback_data processors
- service: orchestration/business rules
- views: UI composition helpers

For now, we keep behavior identical via thin runtime delegates.
"""

from __future__ import annotations

from importlib import import_module
from typing import Optional

from tg_bot.common.outmsg import TgOutMessage


def _dir_browser_module():
    return import_module("tg_bot.features.cloud115.dir_browser")


def _queue_module():
    return import_module("tg_bot.features.cloud115.queue")


def _offline_submit_module():
    return import_module("tg_bot.features.cloud115.offline_submit")


def _login_module():
    return import_module("tg_bot.features.cloud115.login")


def _persistence_module():
    return import_module("tg_bot.features.cloud115.persistence")


async def handle_cmd_dir(chat_id: int, user_id: int) -> None:
    return await _dir_browser_module()._start_dir_browser(chat_id, user_id, edit_message_id=None)


async def handle_cmd_queue(chat_id: int) -> None:
    return await _queue_module().show_queue_overview(chat_id)


async def handle_cloud115_offline(
    chat_id: int,
    urls: list[str],
    *,
    wp_path_id_override: Optional[int] = None,
    user_id: int = 0,
) -> list[TgOutMessage]:
    return await _offline_submit_module().handle_cloud115_offline(
        chat_id,
        urls,
        wp_path_id_override=wp_path_id_override,
        user_id=user_id,
    )


async def start_qrcode_login():
    return await _login_module().start_qrcode_login()


async def persist_cloud115_cookie_async(cookie: str) -> bool:
    return await _persistence_module().persist_cloud115_cookie_async(cookie)


async def persist_cloud115_dir_async(dir_cid: str, dir_name: Optional[str] = None) -> bool:
    return await _persistence_module().persist_cloud115_dir_async(dir_cid, dir_name)


__all__ = [
    "handle_cloud115_offline",
    "start_qrcode_login",
    "persist_cloud115_cookie_async",
    "persist_cloud115_dir_async",
    "handle_cmd_dir",
    "handle_cmd_queue",
]
