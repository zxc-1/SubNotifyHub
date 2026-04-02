from __future__ import annotations

from urllib.parse import urlsplit

from core.logging import get_biz_logger
from domain.events import CoversResolvedContext, RenderedContext
from notifier.service.enrich import _ensure_covers_with_optional_refetch

biz = get_biz_logger(__name__)


def _safe_cover_url(url: str | None) -> str:
    if not url:
        return ""
    try:
        parsed = urlsplit(str(url))
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    except Exception:
        return "<invalid-url>"


def _same_url_without_query(left: str | None, right: str | None) -> bool:
    return bool(left and right and (_safe_cover_url(left) == _safe_cover_url(right)))


def _resolve_cover_sources(
    *,
    fanart_path,
    fanart_url,
    poster_path,
    poster_url,
    local_meta_final,
    tmdb_meta,
) -> tuple[str, str, str]:
    chosen = "fanart" if (fanart_path or fanart_url) else "poster"
    fanart_source = "none"
    if fanart_path:
        fanart_source = "local"
    elif fanart_url:
        if _same_url_without_query(getattr(local_meta_final, "emby_backdrop_url", None), fanart_url):
            fanart_source = "emby"
        elif tmdb_meta and _same_url_without_query(getattr(tmdb_meta, "backdrop_url", None), fanart_url):
            fanart_source = "tmdb"
        else:
            fanart_source = "remote"

    poster_source = "none"
    if poster_path:
        poster_source = "local"
    elif poster_url:
        if _same_url_without_query(getattr(local_meta_final, "emby_primary_url", None), poster_url) or _same_url_without_query(
            getattr(local_meta_final, "emby_image_url", None), poster_url
        ):
            poster_source = "emby"
        elif tmdb_meta and _same_url_without_query(getattr(tmdb_meta, "poster_url", None), poster_url):
            poster_source = "tmdb"
        else:
            poster_source = "remote"
    return chosen, fanart_source, poster_source


def _build_covers_context(ctx: RenderedContext, *, poster_path, poster_url, fanart_path, fanart_url, local_meta_final) -> CoversResolvedContext:
    return CoversResolvedContext(
        **ctx.model_dump(exclude={"poster_path", "poster_url", "fanart_path", "fanart_url", "local_meta_final"}),
        poster_path=poster_path,
        poster_url=poster_url,
        fanart_path=fanart_path,
        fanart_url=fanart_url,
        local_meta_final=local_meta_final,
    )


async def resolve_covers(ctx: RenderedContext) -> CoversResolvedContext:
    """resolve_covers: decide local/remote cover paths and (optional) refetch emby meta."""
    with biz.entry(domain="通知流水线", action="解析封面", group_title="解析封面"):
        item_raw = ctx.item_raw
        item = ctx.item
        local_meta = ctx.local_meta
        tmdb_meta = ctx.tmdb_meta
        nfo_meta = ctx.nfo_meta
        is_adult = ctx.is_adult
        library_name = ctx.library_name

        item_id = item_raw.get("Id")
        biz.step("选图源：解析 poster/fanart 本地路径与远程 URL", i=1, total=2)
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

        biz.ok(
            "✅ 选图源完成：已解析可用封面候选（fanart 优先，poster 兜底）。无需操作。",
            poster_path=bool(poster_path),
            poster_url=bool(poster_url),
            fanart_path=bool(fanart_path),
            fanart_url=bool(fanart_url),
            建议="若经常无 fanart，可检查媒体目录是否有 fanart.jpg 或等待 Emby 生成 Backdrop",
        )
        chosen, fanart_source, poster_source = _resolve_cover_sources(
            fanart_path=fanart_path,
            fanart_url=fanart_url,
            poster_path=poster_path,
            poster_url=poster_url,
            local_meta_final=local_meta_final,
            tmdb_meta=tmdb_meta,
        )

        tmdb_id_source = "none"
        if getattr(local_meta_final, "tmdb_id", None):
            # Best-effort: path/nfo extraction already happened in extract stage.
            # Here we only report whether tmdb_id exists.
            tmdb_id_source = "present"

        biz.ok(
            "✅ 封面决策汇总：已确定本次 TG 主图选择（横图优先，缺失则海报兜底）。无需操作。",
            chosen=chosen,
            fanart_source=fanart_source,
            poster_source=poster_source,
            fanart=_safe_cover_url(fanart_url) if fanart_url else (str(fanart_path)[:120] if fanart_path else ""),
            poster=_safe_cover_url(poster_url) if poster_url else (str(poster_path)[:120] if poster_path else ""),
            tmdb_id=getattr(tmdb_meta, "tmdb_id", None) if tmdb_meta else getattr(local_meta_final, "tmdb_id", None),
            tmdb_id_source=tmdb_id_source,
        )

        biz.step("构建 CoversResolvedContext（下游用于 TG 发送）", i=2, total=2)
        return _build_covers_context(
            ctx,
            poster_path=poster_path,
            poster_url=poster_url,
            fanart_path=fanart_path,
            fanart_url=fanart_url,
            local_meta_final=local_meta_final,
        )
