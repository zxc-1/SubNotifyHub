from __future__ import annotations

from core.logging import get_biz_logger
from domain.events import CoversResolvedContext, RenderedContext
from notifier.service.enrich import _ensure_covers_with_optional_refetch

biz = get_biz_logger(__name__)


async def resolve_covers(ctx: RenderedContext) -> CoversResolvedContext:
    """resolve_covers: decide local/remote cover paths and (optional) refetch emby meta."""
    with biz.entry(domain="Pipeline", action="resolve_covers", group_title="解析封面"):
        item_raw = ctx.item_raw
        item = ctx.item
        local_meta = ctx.local_meta
        tmdb_meta = ctx.tmdb_meta
        nfo_meta = ctx.nfo_meta
        is_adult = ctx.is_adult
        library_name = ctx.library_name

        item_id = item_raw.get("Id")
        biz.step("解析封面路径", i=1, total=2)
        poster_path, poster_url, fanart_path, fanart_url, local_meta_final = await _ensure_covers_with_optional_refetch(
            item_id=item_id,
            item_raw=item_raw,
            item=item,
            local_meta=local_meta,
            tmdb_meta=tmdb_meta,
            nfo_meta=nfo_meta,
            is_adult=is_adult,
            library_name=library_name,
        )

        biz.detail(
            "封面解析完成",
            poster_path=bool(poster_path),
            poster_url=bool(poster_url),
            fanart_path=bool(fanart_path),
            fanart_url=bool(fanart_url),
        )

        biz.step("构建 CoversResolvedContext", i=2, total=2)
        return CoversResolvedContext(
            **ctx.model_dump(exclude={"poster_path", "poster_url", "fanart_path", "fanart_url", "local_meta_final"}),
            poster_path=poster_path,
            poster_url=poster_url,
            fanart_path=fanart_path,
            fanart_url=fanart_url,
            local_meta_final=local_meta_final,
        )
