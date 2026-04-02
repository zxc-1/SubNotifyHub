from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from domain.models import EmbyItem, LocalMeta, NfoMeta, TmdbMeta
from notifier.service.emby import (
    EmbyRequestStats,
)
from notifier.service.emby import (
    _build_emby_backdrop_url_for_item as _emby_build_emby_backdrop_url_for_item,
)
from notifier.service.emby import (
    _build_emby_primary_url_for_item as _emby_build_emby_primary_url_for_item,
)
from notifier.service.emby import (
    _probe_emby_backdrop_url_from_images as _emby_probe_emby_backdrop_url_from_images,
)
from notifier.service.emby import (
    _refetch_item_from_emby as _emby_refetch_item_from_emby,
)

from . import enrich_covers_local_ops, enrich_covers_probe_ops, enrich_covers_remote_ops
from .enrich_covers_shared import safe_url_for_log, trace_info, trace_ok, trace_warn


def _safe_url_for_log(u: Optional[str]) -> str:
    return safe_url_for_log(u)


def _trace_info(emit_trace: bool, msg: str, **kv: Any) -> None:
    trace_info(emit_trace, msg, **kv)


def _trace_ok(emit_trace: bool, msg: str, **kv: Any) -> None:
    trace_ok(emit_trace, msg, **kv)


def _trace_warn(emit_trace: bool, msg: str, **kv: Any) -> None:
    trace_warn(emit_trace, msg, **kv)


def _build_emby_primary_url_for_item(*args, **kwargs):  # type: ignore[no-untyped-def]
    return _emby_build_emby_primary_url_for_item(*args, **kwargs)


def _build_emby_backdrop_url_for_item(*args, **kwargs):  # type: ignore[no-untyped-def]
    return _emby_build_emby_backdrop_url_for_item(*args, **kwargs)


async def _probe_emby_backdrop_url_from_images(*args, **kwargs):  # type: ignore[no-untyped-def]
    return await _emby_probe_emby_backdrop_url_from_images(*args, **kwargs)


async def _refetch_item_from_emby(*args, **kwargs):  # type: ignore[no-untyped-def]
    return await _emby_refetch_item_from_emby(*args, **kwargs)


def _find_local_poster_in_dir(directory: Path) -> Optional[str]:
    return enrich_covers_local_ops.find_local_poster_in_dir(directory)


def _find_poster_near_path(path: str, *, climb: int = 0) -> Optional[str]:
    return enrich_covers_local_ops.find_poster_near_path(path, climb=climb)


def _resolve_local_poster_path(local: LocalMeta, *, media_type: str, emit_trace: bool) -> Optional[str]:
    return enrich_covers_local_ops.resolve_local_poster_path(local, media_type=media_type, emit_trace=emit_trace)


def _resolve_local_fanart_path(
    local: LocalMeta,
    nfo: Optional[NfoMeta],
    *,
    is_adult: bool,
    media_type: str,
    emit_trace: bool,
) -> Optional[str]:
    return enrich_covers_local_ops.resolve_local_fanart_path(
        local,
        nfo,
        is_adult=is_adult,
        media_type=media_type,
        emit_trace=emit_trace,
    )


def _resolve_adult_local_fanart(media_dir: Path, nfo: Optional[NfoMeta]) -> Optional[str]:
    return enrich_covers_local_ops.resolve_adult_local_fanart(media_dir, nfo)


def _resolve_remote_poster_url(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    nfo: Optional[NfoMeta],
    *,
    is_adult: bool,
    emit_trace: bool,
) -> Optional[str]:
    return enrich_covers_remote_ops.resolve_remote_poster_url(local, tmdb, nfo, is_adult=is_adult, emit_trace=emit_trace)


def _resolve_remote_fanart_url(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    *,
    emit_trace: bool,
) -> Optional[str]:
    return enrich_covers_remote_ops.resolve_remote_fanart_url(local, tmdb, emit_trace=emit_trace)


def _resolve_poster_and_fanart(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    nfo: Optional[NfoMeta],
    is_adult: bool,
    *,
    emit_trace: bool = False,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    return enrich_covers_remote_ops.resolve_poster_and_fanart(local, tmdb, nfo, is_adult, emit_trace=emit_trace)


def _resolve_cover(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    nfo: Optional[NfoMeta],
    is_adult: bool,
) -> Tuple[Optional[str], Optional[str]]:
    return enrich_covers_remote_ops.resolve_cover(local, tmdb, nfo, is_adult)


def _is_probably_invalid_emby_backdrop_url(url: Optional[str]) -> bool:
    return enrich_covers_remote_ops.is_probably_invalid_emby_backdrop_url(url)


async def _maybe_cache_adult_poster(
    *,
    poster_path: Optional[str],
    local_meta: LocalMeta,
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
) -> Optional[str]:
    return await enrich_covers_probe_ops.maybe_cache_adult_poster(
        poster_path=poster_path,
        local_meta=local_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
    )


def _log_emby_summary(stats: EmbyRequestStats) -> None:
    enrich_covers_probe_ops.log_emby_summary(stats)


def _recompute_cover_candidates(
    *,
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    return enrich_covers_probe_ops.recompute_cover_candidates(
        local_meta=local_meta,
        tmdb_meta=tmdb_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
    )


async def _try_emby_fast_probe(
    *,
    item_id: Optional[str],
    item_raw: Dict[str, Any],
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    budget_ms: int,
) -> Optional[Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta]]:
    return await enrich_covers_probe_ops.try_emby_fast_probe(
        item_id=item_id,
        item_raw=item_raw,
        local_meta=local_meta,
        tmdb_meta=tmdb_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
        budget_ms=budget_ms,
    )


async def _try_tmdb_fast_probe(
    *,
    item_id: Optional[str],
    item: EmbyItem,
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    budget_ms: int,
) -> Optional[Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta, Optional[TmdbMeta]]]:
    return await enrich_covers_probe_ops.try_tmdb_fast_probe(
        item_id=item_id,
        item=item,
        local_meta=local_meta,
        tmdb_meta=tmdb_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
        budget_ms=budget_ms,
    )


async def _run_fast_probe_if_enabled(
    *,
    settings,
    item_id: Optional[str],
    item_raw: Dict[str, Any],
    item: EmbyItem,
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    fanart_path: Optional[str],
    fanart_url: Optional[str],
) -> Tuple[Optional[Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta]], Optional[TmdbMeta]]:
    return await enrich_covers_probe_ops.run_fast_probe_if_enabled(
        settings=settings,
        item_id=item_id,
        item_raw=item_raw,
        item=item,
        local_meta=local_meta,
        tmdb_meta=tmdb_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
        fanart_path=fanart_path,
        fanart_url=fanart_url,
    )


def _build_fresh_local_meta(
    *,
    item_id: str,
    fresh_raw: Dict[str, Any],
    local_meta: LocalMeta,
    library_name: Optional[str],
) -> Optional[Tuple[EmbyItem, LocalMeta]]:
    return enrich_covers_probe_ops.build_fresh_local_meta(
        item_id=item_id,
        fresh_raw=fresh_raw,
        local_meta=local_meta,
        library_name=library_name,
    )


async def _wait_for_emby_fanart(
    *,
    item_id: str,
    local_meta: LocalMeta,
    item_raw: Dict[str, Any],
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    library_name: Optional[str],
    poster_path: Optional[str],
    poster_url: Optional[str],
    fanart_path: Optional[str],
    fanart_url: Optional[str],
    max_wait: int,
    interval: int,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta]:
    return await enrich_covers_probe_ops.wait_for_emby_fanart(
        item_id=item_id,
        local_meta=local_meta,
        item_raw=item_raw,
        tmdb_meta=tmdb_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
        library_name=library_name,
        poster_path=poster_path,
        poster_url=poster_url,
        fanart_path=fanart_path,
        fanart_url=fanart_url,
        max_wait=max_wait,
        interval=interval,
    )


async def _ensure_covers_with_optional_refetch(
    item_id: Optional[str],
    item_raw: Dict[str, Any],
    item: EmbyItem,
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    library_name: Optional[str],
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta]:
    return await enrich_covers_probe_ops.ensure_covers_with_optional_refetch(
        item_id=item_id,
        item_raw=item_raw,
        item=item,
        local_meta=local_meta,
        tmdb_meta=tmdb_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
        library_name=library_name,
    )
