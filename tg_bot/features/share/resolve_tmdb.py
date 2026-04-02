"""TMDB resolving for share links (compat facade).

The full resolver implementation lives in `resolve_tmdb_core.py`.
This file keeps the stable import path used by other modules.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any


def _usecase_module():
    return import_module("tg_bot.features.share.resolver.usecase")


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
    return await _usecase_module()._resolve_tmdb_for_share(
        chat_id=chat_id,
        user_id=user_id,
        share_url=share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        explicit_tmdb_id=explicit_tmdb_id,
    )


__all__ = ["_resolve_tmdb_for_share"]
