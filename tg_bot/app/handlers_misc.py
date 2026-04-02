from __future__ import annotations

import importlib
from typing import Any, Dict, List, Optional


def _http_other_feature_module():
    return importlib.import_module("tg_bot.features.http_other")


async def handle_http_other_summary(
    *,
    chat_id: int,
    user_id: int,
    share_urls: List[str],
    http_other_urls: List[str],
    http_other_ctx: Optional[Dict[str, Any]],
    tmdb_id: Optional[int],
    season: Optional[int],
    hint_text: Optional[str],
    wp_path_id: Optional[int],
) -> None:
    await _http_other_feature_module().send_http_other_summary(
        chat_id=chat_id,
        user_id=user_id,
        share_urls=list(share_urls or []),
        http_other_urls=list(http_other_urls or []),
        http_other_ctx=http_other_ctx,
        tmdb_id=tmdb_id,
        season=season,
        hint_text=hint_text,
        wp_path_id=wp_path_id,
    )
