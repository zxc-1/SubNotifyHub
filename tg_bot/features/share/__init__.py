"""Share-link feature slice.

This package exposes a stable import surface for the share-link flows.
Internal implementation lives in this package (service/resolve/callbacks/views).
"""

from .callbacks import process_pick_callback
from .handlers import handle_cmd_map, handle_cmd_unbind, handle_share_link, handle_share_without_tmdb

__all__ = [
    "handle_cmd_map",
    "handle_cmd_unbind",
    "handle_share_link",
    "handle_share_without_tmdb",
    "process_pick_callback",
]


def register_callbacks(reg) -> None:
    from tg_bot.common.pick_ui import CB_PREFIX

    reg.add_prefix(CB_PREFIX, process_pick_callback, name="picker")


def register_commands(reg, *, chat_id: int, user_id: int, chat_type: str, args, arg_text: str) -> None:
    async def _cmd_map() -> None:
        await handle_cmd_map(chat_id, list(args or []))

    async def _cmd_unbind() -> None:
        await handle_cmd_unbind(chat_id, list(args or []))

    reg.add(["map"], _cmd_map)
    reg.add(["unbind"], _cmd_unbind)
