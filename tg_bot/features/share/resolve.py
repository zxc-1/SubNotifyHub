"""Share feature: resolve entrypoints (compat wrapper).

This module mirrors tg_bot/share_flow_resolve.py but lives under tg_bot.features.share.
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import Any, Optional


def _share_usecase_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_usecase")


def _resolve_no_tmdb_module() -> ModuleType:
    return import_module("tg_bot.features.share.resolve_no_tmdb")


def _resolve_tmdb_module() -> ModuleType:
    return import_module("tg_bot.features.share.resolve_tmdb")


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
    return await _share_usecase_module().handle_share_link(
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
    return await _resolve_no_tmdb_module().handle_share_without_tmdb(
        chat_id,
        user_id,
        share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        edit_message_id=edit_message_id,
        share_submit_gateway=share_submit_gateway,
    )


async def _resolve_tmdb_for_share(
    *,
    chat_id: int,
    user_id: int,
    share_url: str,
    hint_text: str | None = None,
    hint_text_raw: str | None = None,
    season_hint: int | None = None,
    explicit_tmdb_id: int | None = None,
) -> dict[str, Any]:
    return await _resolve_tmdb_module()._resolve_tmdb_for_share(
        chat_id=chat_id,
        user_id=user_id,
        share_url=share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        explicit_tmdb_id=explicit_tmdb_id,
    )


__all__ = ["handle_share_link", "handle_share_without_tmdb", "_resolve_tmdb_for_share"]
