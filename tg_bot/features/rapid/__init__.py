"""Netdisk Rapid Telegram feature slice."""

from __future__ import annotations

from importlib import import_module
from typing import Any


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _rapid_cb_prefix() -> str:
    return str(_prefixes_module().CBPrefix.RAPID)


def _callbacks_module():
    return import_module("tg_bot.features.rapid.callbacks")


def _handlers_module():
    return import_module("tg_bot.features.rapid.handlers")


async def send_rapid_menu(chat_id: int, user_id: int, *, edit_message_id: int | None = None) -> None:
    return await _handlers_module().send_rapid_menu(chat_id, user_id, edit_message_id=edit_message_id)


async def process_rapid_callback(cb: dict[str, Any]) -> None:
    return await _callbacks_module().process_rapid_callback(cb)


def register_callbacks(reg) -> None:
    reg.add_prefix(_rapid_cb_prefix(), process_rapid_callback, name="rapid")


def register_commands(reg, *, chat_id: int, user_id: int, chat_type: str, args, arg_text: str) -> None:
    async def _cmd_rapid() -> None:
        text = str(arg_text or "").strip() or " ".join(str(item) for item in (args or []) if str(item).strip())
        await _handlers_module().handle_rapid_command(chat_id=chat_id, user_id=user_id, arg_text=text)

    reg.add(["rapid"], _cmd_rapid)


def register_url_handlers(reg) -> None:
    reg.add(name="rapid_share_url", match=_handlers_module().is_rapid_share_url, handle_one=_handlers_module().handle_rapid_url)


__all__ = [
    "process_rapid_callback",
    "register_callbacks",
    "register_commands",
    "register_url_handlers",
    "send_rapid_menu",
]
