from __future__ import annotations

from typing import Optional, Tuple

from domain.models import LocalMeta, NfoMeta, TmdbMeta
from notifier.errors import categorize_exc

from . import enrich_covers_local_ops
from .enrich_covers_shared import safe_url_for_log, trace_info, trace_ok, trace_warn


def resolve_remote_poster_url(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    nfo: Optional[NfoMeta],
    *,
    is_adult: bool,
    emit_trace: bool,
) -> Optional[str]:
    poster_url = None
    try:
        if is_adult and nfo and getattr(nfo, "cover_url", None):
            poster_url = str(nfo.cover_url)
    except Exception as exc:
        trace_warn(
            emit_trace,
            "⚠️ 获取远程 poster（NFO cover_url）失败：读取 NFO 字段异常，将继续尝试 Emby/TMDB。建议检查 NFO 结构/字段是否正确。",
            错误类型=categorize_exc(exc),
            错误=type(exc).__name__,
            exc=exc,
        )

    if is_adult:
        if poster_url:
            trace_ok(
                emit_trace,
                "✅ 获取远程 poster（NFO cover_url）成功：已获得封面 URL。将作为 poster 兜底进入发送阶段。",
                地址=safe_url_for_log(poster_url),
            )
        else:
            trace_info(emit_trace, "ℹ️ 获取远程 poster（NFO cover_url）未命中：NFO 未提供 cover_url。将继续尝试 Emby poster URL。")

    if not poster_url:
        poster_url = getattr(local, "emby_primary_url", None) or getattr(local, "emby_image_url", None)
    if poster_url and not is_adult:
        trace_ok(
            emit_trace,
            "✅ 获取远程 poster（Emby Primary）成功：已获得海报 URL。将作为 poster 兜底进入发送阶段。",
            地址=safe_url_for_log(poster_url),
        )
    elif not is_adult:
        trace_info(emit_trace, "ℹ️ 获取远程 poster（Emby Primary）未命中：Emby 未提供海报 URL。将继续尝试 TMDB poster URL。")

    if not poster_url and tmdb:
        poster_url = tmdb.poster_url
        if poster_url:
            trace_ok(
                emit_trace,
                "✅ 获取远程 poster（TMDB Poster）成功：已获得海报 URL。将作为最终兜底进入发送阶段。",
                地址=safe_url_for_log(poster_url),
            )
        else:
            trace_info(emit_trace, "ℹ️ 获取远程 poster（TMDB Poster）未命中：TMDB 未返回海报 URL。可能需要回退为纯文本。")
    return poster_url


def resolve_remote_fanart_url(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    *,
    emit_trace: bool,
) -> Optional[str]:
    fanart_url = getattr(local, "emby_backdrop_url", None)
    if fanart_url:
        trace_ok(
            emit_trace,
            "✅ 获取远程 fanart（Emby Backdrop）成功：已获得背景图 URL。将作为 fanart 候选进入发送阶段。",
            地址=safe_url_for_log(fanart_url),
        )
        return fanart_url

    trace_info(emit_trace, "ℹ️ 获取远程 fanart（Emby Backdrop）未命中：Emby 未提供背景图 URL。将继续尝试 TMDB backdrop URL。")
    if tmdb:
        fanart_url = tmdb.backdrop_url
        if fanart_url:
            trace_ok(
                emit_trace,
                "✅ 获取远程 fanart（TMDB Backdrop）成功：已获得背景图 URL。将作为 fanart 候选进入发送阶段。",
                地址=safe_url_for_log(fanart_url),
            )
        else:
            trace_info(emit_trace, "ℹ️ 获取远程 fanart（TMDB Backdrop）未命中：TMDB 未返回背景图 URL。将回退使用 poster 兜底。")
    return fanart_url


def resolve_poster_and_fanart(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    nfo: Optional[NfoMeta],
    is_adult: bool,
    *,
    emit_trace: bool = False,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    media_type = (local.media_type or "").lower()
    poster_path = enrich_covers_local_ops.resolve_local_poster_path(local, media_type=media_type, emit_trace=emit_trace)
    fanart_path = enrich_covers_local_ops.resolve_local_fanart_path(
        local,
        nfo,
        is_adult=is_adult,
        media_type=media_type,
        emit_trace=emit_trace,
    )
    poster_url = resolve_remote_poster_url(local, tmdb, nfo, is_adult=is_adult, emit_trace=emit_trace)
    fanart_url = resolve_remote_fanart_url(local, tmdb, emit_trace=emit_trace)
    return poster_path, poster_url, fanart_path, fanart_url


def resolve_cover(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    nfo: Optional[NfoMeta],
    is_adult: bool,
) -> Tuple[Optional[str], Optional[str]]:
    poster_path, poster_url, fanart_path, fanart_url = resolve_poster_and_fanart(local, tmdb, nfo, is_adult, emit_trace=False)
    return (poster_path or fanart_path), (poster_url or fanart_url)


def is_probably_invalid_emby_backdrop_url(url: Optional[str]) -> bool:
    if not url:
        return False
    value = str(url)
    return ("/Images/Backdrop/" in value) and ("tag=" not in value)
