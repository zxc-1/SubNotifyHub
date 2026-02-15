"""MediaHelp helper feature slice.

Canonical re-exports for dispatcher.
"""

from .callbacks import process_menu_callback
from .handlers import handle_cmd_run, handle_cmd_search, handle_cmd_sub

__all__ = ["handle_cmd_run", "handle_cmd_search", "handle_cmd_sub", "process_menu_callback"]


def register_callbacks(reg) -> None:
    from tg_bot.common.menu import _MENU_CB_PREFIX

    reg.add_prefix(_MENU_CB_PREFIX, process_menu_callback, name="menu")


def register_commands(reg, *, chat_id: int, user_id: int, chat_type: str, args, arg_text: str) -> None:
    async def _cmd_sub() -> None:
        await handle_cmd_sub(chat_id)

    async def _cmd_run() -> None:
        await handle_cmd_run(chat_id, [arg_text] if arg_text else [])

    async def _cmd_search(do_subscribe: bool) -> None:
        await handle_cmd_search(chat_id, user_id, arg_text, do_subscribe=do_subscribe)

    reg.add(["sub", "subs"], _cmd_sub)
    reg.add(["run"], _cmd_run)
    reg.add(["search"], lambda: _cmd_search(False))
    reg.add(["s"], lambda: _cmd_search(True))
