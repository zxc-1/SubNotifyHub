from __future__ import annotations

from .models import ForwardSubscribePayload
from .subscriptions_core import _tmdb_title, fetch_tmdb_by_id, guess_media_type


class CatalogResolver:
    """补齐订阅工作流需要的基础目录信息。"""

    async def enrich_payload(self, payload: ForwardSubscribePayload) -> ForwardSubscribePayload:
        if payload.name and str(payload.name).strip():
            return payload

        try:
            tmdb_id = int(payload.tmdbid)
        except (ValueError, TypeError):
            return payload

        media_type = guess_media_type(payload)
        meta = await fetch_tmdb_by_id(tmdb_id, media_type)
        title = _tmdb_title(meta)

        if not title:
            other_type = "movie" if media_type == "tv" else "tv"
            meta = await fetch_tmdb_by_id(tmdb_id, other_type)
            title = _tmdb_title(meta)
            if title:
                media_type = other_type

        if not title:
            title = f"TMDB:{tmdb_id}"

        return payload.model_copy(update={"name": title, "type": media_type})
