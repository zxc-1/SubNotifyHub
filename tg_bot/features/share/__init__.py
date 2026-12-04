"""Share-link feature slice.

This package exposes a stable import surface for the share-link flows.
Internal implementation lives in this package (service/resolve/callbacks/views).
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import Any, Optional

from core.logging import get_biz_logger

biz = get_biz_logger("tg_bot.features.share.callbacks")


def _callbacks_module() -> ModuleType:
    return import_module("tg_bot.features.share.callbacks")


def _command_flow_module() -> ModuleType:
    return import_module("tg_bot.features.share.command_flow")


def _resolve_module() -> ModuleType:
    return import_module("tg_bot.features.share.resolve")


async def handle_cmd_map(chat_id: int, args: list[str]) -> Any:
    return await _command_flow_module().run_map_command(chat_id, args, logger=biz)


async def handle_cmd_unbind(chat_id: int, args: list[str]) -> Any:
    return await _command_flow_module().run_unbind_command(chat_id, args, logger=biz)


async def handle_share_link(
    chat_id: int,
    tmdb_id: int,
    share_url: str,
    *,
    user_id: int | None = None,
    season: Optional[int] = None,
    media_type: Optional[str] = None,
    file_sig: Optional[str] = None,
    picked: Optional[dict[str, Any]] = None,
    share_title_hint: Optional[str] = None,
    auto_matched: bool = False,
) -> Any:
    return await _resolve_module().handle_share_link(
        chat_id,
        tmdb_id,
        share_url,
        user_id=user_id,
        season=season,
        media_type=media_type,
        file_sig=file_sig,
        picked=picked,
        share_title_hint=share_title_hint,
        auto_matched=auto_matched,
    )


async def handle_share_without_tmdb(
    chat_id: int,
    user_id: int,
    share_url: str,
    *,
    hint_text: Optional[str] = None,
    hint_text_raw: Optional[str] = None,
    season_hint: Optional[int] = None,
    edit_message_id: Optional[int] = None,
    share_submit_gateway: Any | None = None,
) -> None:
    return await _resolve_module().handle_share_without_tmdb(
        chat_id,
        user_id,
        share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        edit_message_id=edit_message_id,
        share_submit_gateway=share_submit_gateway,
    )


async def process_pick_callback(cb: dict[str, Any]) -> None:
    return await _callbacks_module().process_pick_callback(cb)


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
