"""MediaHelp helper feature slice.

Canonical re-exports for dispatcher.
"""

from __future__ import annotations

from importlib import import_module


def _menu_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.MENU)


def _callbacks_module():
    return import_module("tg_bot.features.mediahelp.callbacks")


def _handlers_module():
    return import_module("tg_bot.features.mediahelp.handlers")


async def process_menu_callback(cb) -> None:
    return await _callbacks_module().process_menu_callback(cb)


async def handle_cmd_sub(chat_id: int, user_id: int = 0) -> None:
    if user_id:
        return await _handlers_module().handle_cmd_sub(chat_id, user_id)
    return await _handlers_module().handle_cmd_sub(chat_id)


async def handle_cmd_run(chat_id: int, args: list[str], *, user_id: int | None = None) -> None:
    if user_id is not None:
        return await _handlers_module().handle_cmd_run(chat_id, args, user_id=user_id)
    return await _handlers_module().handle_cmd_run(chat_id, args)


async def handle_cmd_search(chat_id: int, user_id: int, query: str, *, do_subscribe: bool = True) -> None:
    return await _handlers_module().handle_cmd_search(
        chat_id,
        user_id,
        query,
        do_subscribe=do_subscribe,
    )


__all__ = ["handle_cmd_run", "handle_cmd_search", "handle_cmd_sub", "process_menu_callback"]


def register_callbacks(reg) -> None:
    reg.add_prefix(_menu_cb_prefix(), process_menu_callback, name="menu")


def register_commands(reg, *, chat_id: int, user_id: int, chat_type: str, args, arg_text: str) -> None:
    async def _cmd_sub() -> None:
        await handle_cmd_sub(chat_id, user_id)

    async def _cmd_run() -> None:
        await handle_cmd_run(chat_id, [arg_text] if arg_text else [], user_id=user_id)

    async def _cmd_search(do_subscribe: bool) -> None:
        await handle_cmd_search(chat_id, user_id, arg_text, do_subscribe=do_subscribe)

    reg.add(["sub", "subs"], _cmd_sub)
    reg.add(["run"], _cmd_run)
    reg.add(["search"], lambda: _cmd_search(False))
    reg.add(["s"], lambda: _cmd_search(True))
