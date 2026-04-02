"""Douban hotlist feature: command handlers."""

from __future__ import annotations

from importlib import import_module


def _commands_module():
    return import_module("tg_bot.features.hotlist.commands")


async def handle_cmd_hotlist(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_add(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_add(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_builtin(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_builtin(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_del(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_del(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_ignore(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_ignore(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_ignores(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_ignores(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_unignore(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_unignore(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_subs(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_subs(chat_id, user_id, chat_type, text)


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
