"""Douban hotlist: resolver (use-cases / orchestration).

Parsing & normalization are kept in parser.py (pure functions).
Network IO is kept in fetcher.py.

This module focuses on caching, TMDB resolution strategy and subscription orchestration.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger, get_biz_logger_adapter, is_detail_enabled

from . import resolver_context_ops, resolver_subscription_ops, resolver_tmdb_ops
from .automation import ADMISSION_REASONS
from .flow_types import HotlistResolveContext
from .parser_hotlist_ops import _trusted_media_type, _trusted_year
from .tmdb_lists import parse_tmdb_subject

logger = get_biz_logger_adapter(__name__)
biz = get_biz_logger(__name__)


def _uniq(parts: List[str]) -> List[str]:
    return resolver_context_ops._uniq(parts)


def _aka_confirms_season(aka_list: List[str], season: int) -> bool:
    return resolver_context_ops._aka_confirms_season(aka_list, season)


async def resolve_subject_meta(subject_id: str, *, required_fields: set[str] | None = None) -> Dict[str, Any]:
    if required_fields is None:
        return await resolver_context_ops.resolve_subject_meta(subject_id)
    return await resolver_context_ops.resolve_subject_meta(subject_id, required_fields=required_fields)


async def resolve_subject_aka(subject_id: str) -> List[str]:
    return await resolver_context_ops.resolve_subject_aka(subject_id)


async def resolve_imdb_id(subject_id: str) -> Optional[str]:
    return await resolver_context_ops.resolve_imdb_id(subject_id)


async def resolve_tmdb_by_imdb(imdb_id: str, *, prefer_media_type: str = "") -> Optional[Dict[str, Any]]:
    return await resolver_tmdb_ops.resolve_tmdb_by_imdb(imdb_id, prefer_media_type=prefer_media_type)


def _normalize_tmdb_prefer_media_type(prefer_media_type: str) -> str:
    return resolver_tmdb_ops.normalize_tmdb_prefer_media_type(prefer_media_type)


def _build_title_tmdb_cache_key(title: str, *, year: Optional[int], prefer_media_type: str) -> str:
    return resolver_tmdb_ops._build_title_tmdb_cache_key(title, year=year, prefer_media_type=prefer_media_type)


async def _read_title_tmdb_cache(
    cache_key: str,
    *,
    query_title: str,
    year: Optional[int],
    prefer_media_type: str,
    detail: bool,
) -> Optional[Dict[str, Any]]:
    return await resolver_tmdb_ops._read_title_tmdb_cache(
        cache_key,
        query_title=query_title,
        year=year,
        prefer_media_type=prefer_media_type,
        detail=detail,
    )


async def _write_title_tmdb_cache(cache_key: str, payload: Dict[str, Any], *, query_title: str, ttl_sec: int) -> None:
    await resolver_tmdb_ops._write_title_tmdb_cache(cache_key, payload, query_title=query_title, ttl_sec=ttl_sec)


async def _import_tmdb_title_search_deps() -> tuple[Any, Any]:
    return await resolver_tmdb_ops._import_tmdb_title_search_deps()


def _build_title_query_variants(query_title: str) -> List[str]:
    return resolver_tmdb_ops._build_title_query_variants(query_title)


async def _search_tmdb_title_variant(search_fn: Any, query_title: str, *, year: Optional[int], fallback: bool = False) -> list[Any]:
    return await resolver_tmdb_ops._search_tmdb_title_variant(search_fn, query_title, year=year, fallback=fallback)


async def _search_tmdb_title_candidates(
    search_fn: Any,
    *,
    query_title: str,
    year: Optional[int],
    detail: bool,
    prefer_media_type: str = "",
    score_fn: Any = None,
) -> tuple[list[Any], List[str]]:
    return await resolver_tmdb_ops._search_tmdb_title_candidates(
        search_fn,
        query_title=query_title,
        year=year,
        detail=detail,
        prefer_media_type=prefer_media_type,
        score_fn=score_fn,
    )


def _candidate_vote_count(candidate: Any) -> int:
    return resolver_tmdb_ops._candidate_vote_count(candidate)


def _score_tmdb_title_candidate(
    candidate: Any,
    *,
    query_title: str,
    year: Optional[int],
    prefer_media_type: str,
    score_fn: Any,
) -> tuple[Optional[float], str]:
    return resolver_tmdb_ops._score_tmdb_title_candidate(
        candidate,
        query_title=query_title,
        year=year,
        prefer_media_type=prefer_media_type,
        score_fn=score_fn,
    )


def _log_tmdb_top_candidates(scored: List[Tuple[float, Any]]) -> None:
    resolver_tmdb_ops._log_tmdb_top_candidates(scored)


def _pick_best_tmdb_title_candidate(
    candidates: list[Any],
    *,
    query_title: str,
    year: Optional[int],
    prefer_media_type: str,
    score_fn: Any,
    detail: bool,
) -> tuple[Optional[Dict[str, Any]], float]:
    return resolver_tmdb_ops._pick_best_tmdb_title_candidate(
        candidates,
        query_title=query_title,
        year=year,
        prefer_media_type=prefer_media_type,
        score_fn=score_fn,
        detail=detail,
    )


def _log_title_tmdb_no_candidates(
    *,
    query_title: str,
    year: Optional[int],
    prefer_media_type: str,
    tried: List[str],
    detail: bool,
) -> None:
    resolver_tmdb_ops._log_title_tmdb_no_candidates(
        query_title=query_title,
        year=year,
        prefer_media_type=prefer_media_type,
        tried=tried,
        detail=detail,
    )


async def resolve_tmdb_by_title(title: str, *, year: Optional[int] = None, prefer_media_type: str = "") -> Optional[Dict[str, Any]]:
    return await resolver_tmdb_ops.resolve_tmdb_by_title(title, year=year, prefer_media_type=prefer_media_type)


async def ensure_auto_subscription(
    *,
    tmdb_id: int,
    media_type: str,
    name: str = "",
    year: Optional[int] = None,
    season: Optional[int] = None,
    source_tag: Optional[str] = None,
    source_label: Optional[str] = None,
    source_value: Optional[str] = None,
) -> Tuple[bool, str]:
    return await resolver_subscription_ops.ensure_auto_subscription(
        tmdb_id=tmdb_id,
        media_type=media_type,
        name=name,
        year=year,
        season=season,
        source_tag=source_tag,
        source_label=source_label,
        source_value=source_value,
    )


def _build_resolve_context(
    subject_id: str,
    *,
    title_hint: Optional[str],
    prefer_media_type: Optional[str],
    source_tag: Optional[str],
    source_label: Optional[str],
    source_value: Optional[str],
    year_hint: Optional[int] = None,
    media_type_hint: Optional[str] = None,
) -> HotlistResolveContext:
    ctx = resolver_context_ops.build_resolve_context(
        subject_id,
        title_hint=title_hint,
        prefer_media_type=prefer_media_type,
        source_tag=source_tag,
        source_label=source_label,
        source_value=source_value,
    )
    ctx.year_hint = _trusted_year(year_hint)
    ctx.media_type_hint = _trusted_media_type(media_type_hint) or ""
    if ctx.media_type_hint and not ctx.prefer_media_type:
        ctx.prefer_media_type = ctx.media_type_hint
    return ctx


def _log_resolve_start(ctx: HotlistResolveContext) -> None:
    resolver_context_ops.log_resolve_start(ctx)


async def _load_resolve_meta(ctx: HotlistResolveContext, *, detail: bool) -> Optional[int]:
    if ctx.year_hint is not None and ctx.media_type_hint and _expected_title(ctx):
        ctx.meta = {"year": ctx.year_hint, "media_type_hint": ctx.media_type_hint, "known_fields": ["year", "media_type_hint"]}
        imdb_id = await resolver_context_ops.resolve_imdb_id(ctx.subject_id, cache_only=True)
        if imdb_id:
            ctx.meta["imdb_id"] = imdb_id
            ctx.meta["known_fields"].append("imdb_id")
        return ctx.year_hint
    year = await resolver_context_ops.load_resolve_meta(ctx, detail=detail)
    if ctx.year_hint is not None:
        ctx.meta["year"] = ctx.year_hint
        year = ctx.year_hint
    if ctx.media_type_hint:
        ctx.meta["media_type_hint"] = ctx.media_type_hint
        ctx.prefer_media_type = ctx.media_type_hint
    return year


async def _maybe_confirm_suffix_season(ctx: HotlistResolveContext) -> None:
    await resolver_context_ops.maybe_confirm_suffix_season(ctx)


def _expected_title(ctx: HotlistResolveContext) -> str:
    return resolver_context_ops.expected_title(ctx)


def _log_imdb_title_mismatch(ctx: HotlistResolveContext, tmdb_payload: Dict[str, Any]) -> None:
    resolver_context_ops.log_imdb_title_mismatch(ctx, tmdb_payload)


async def _resolve_tmdb_from_imdb(ctx: HotlistResolveContext, *, detail: bool) -> None:
    # 完整的豆瓣身份足够走严格标题匹配，无须再为可选 IMDb 抓详情。
    if not ctx.meta.get("imdb_id") and _expected_title(ctx) and _trusted_year(ctx.meta.get("year")) and _trusted_media_type(ctx.meta.get("media_type_hint")):
        return
    await resolver_tmdb_ops.resolve_tmdb_from_imdb(ctx, detail=detail)


async def _resolve_tmdb_from_title(ctx: HotlistResolveContext, *, year_hint: Optional[int], detail: bool) -> None:
    await resolver_tmdb_ops.resolve_tmdb_from_title(ctx, year_hint=year_hint, detail=detail)


async def _maybe_retry_tv_title_search(ctx: HotlistResolveContext, *, year_hint: Optional[int]) -> None:
    await resolver_tmdb_ops.maybe_retry_tv_title_search(ctx, year_hint=year_hint)


def _resolve_tmdb_failure(ctx: HotlistResolveContext) -> Tuple[bool, str]:
    return resolver_tmdb_ops.resolve_tmdb_failure(ctx)


def _resolve_subscription_year(ctx: HotlistResolveContext, *, year_hint: Optional[int]) -> Optional[int]:
    return resolver_subscription_ops.resolve_subscription_year(ctx, year_hint=year_hint)


async def resolve_and_subscribe(
    subject_id: str,
    *,
    title_hint: Optional[str] = None,
    prefer_media_type: Optional[str] = None,
    source_tag: Optional[str] = None,
    source_label: Optional[str] = None,
    source_value: Optional[str] = None,
    year_hint: Optional[int] = None,
    media_type_hint: Optional[str] = None,
) -> Tuple[bool, str]:
    """Resolve a Douban subject to TMDB and create MediaHelp subscription."""
    tmdb_subject = parse_tmdb_subject(subject_id)
    if tmdb_subject is not None:
        return await _subscribe_tmdb_subject(
            subject_id,
            tmdb_subject,
            title_hint=title_hint,
            year_hint=year_hint,
            prefer_media_type=prefer_media_type,
            source=(source_tag, source_label, source_value),
        )
    ctx = _build_resolve_context(
        subject_id,
        title_hint=title_hint,
        prefer_media_type=prefer_media_type,
        source_tag=source_tag,
        source_label=source_label,
        source_value=source_value,
        year_hint=year_hint,
        media_type_hint=media_type_hint,
    )
    if not ctx.subject_id:
        return False, "empty_subject_id"
    if ctx.season_hint and (ctx.prefer_media_type == "movie" or ctx.media_type_hint == "movie"):
        return False, "media_type_season_conflict"
    if ctx.media_type_hint and ctx.prefer_media_type != ctx.media_type_hint:
        return False, "media_type_hint_conflict"

    detail = is_detail_enabled()
    _log_resolve_start(ctx)
    year_hint = await _load_resolve_meta(ctx, detail=detail)
    await _maybe_confirm_suffix_season(ctx)
    if ctx.season_hint and _normalize_tmdb_prefer_media_type(ctx.meta.get("media_type_hint")) == "movie":
        return False, "media_type_season_conflict"
    await _resolve_tmdb_from_imdb(ctx, detail=detail)
    if not ctx.tmdb:
        await _resolve_tmdb_from_title(ctx, year_hint=year_hint, detail=detail)
    await _maybe_retry_tv_title_search(ctx, year_hint=year_hint)
    if not ctx.tmdb:
        return _resolve_tmdb_failure(ctx)

    tmdb_id = int(ctx.tmdb.get("tmdb_id") or 0)
    if tmdb_id <= 0:
        biz.warn(
            "⚠️ 解析失败：TMDB ID 无效。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            subject_id=ctx.subject_id,
            imdb_id=ctx.imdb_id or None,
        )
        return False, "no_tmdb"

    identity_error = resolver_tmdb_ops.resolved_identity_error(ctx, year_hint=year_hint)
    if identity_error:
        return False, identity_error
    media_type = _normalize_tmdb_prefer_media_type(ctx.tmdb.get("media_type"))

    if detail:
        biz.detail_step("创建订阅", i=4, total=4, tmdb_id=tmdb_id, media_type=str(ctx.tmdb.get("media_type") or "") or ctx.prefer_media_type)
    sub_ok, sub_detail = await ensure_auto_subscription(
        tmdb_id=tmdb_id,
        media_type=media_type,
        name=str(ctx.tmdb.get("name") or ""),
        year=_resolve_subscription_year(ctx, year_hint=year_hint),
        season=(int(ctx.season_hint) if isinstance(ctx.season_hint, int) and ctx.season_hint > 0 else None),
        source_tag=ctx.source_tag,
        source_label=ctx.source_label,
        source_value=ctx.source_value,
    )
    return _subscription_outcome(ctx.subject_id, tmdb_id, media_type, str(ctx.tmdb.get("name") or ""), sub_ok, sub_detail)


async def _subscribe_tmdb_subject(subject_id, tmdb_subject, *, title_hint, year_hint, prefer_media_type, source) -> Tuple[bool, str]:
    media_type, tmdb_id = tmdb_subject
    preferred = _normalize_tmdb_prefer_media_type(prefer_media_type or "")
    if preferred and preferred != media_type:
        return False, "media_type_hint_conflict"
    source_tag, source_label, source_value = source
    sub_ok, sub_detail = await ensure_auto_subscription(
        tmdb_id=tmdb_id,
        media_type=media_type,
        name=str(title_hint or ""),
        year=year_hint if isinstance(year_hint, int) else None,
        season=None,
        source_tag=source_tag,
        source_label=source_label,
        source_value=source_value,
    )
    return _subscription_outcome(subject_id, tmdb_id, media_type, str(title_hint or ""), sub_ok, sub_detail)


def _subscription_outcome(subject_id, tmdb_id, media_type, name, sub_ok, sub_detail) -> Tuple[bool, str]:
    # Automation decisions (blacklist, Emby presence) keep their own reason for the round history.
    if sub_detail in ADMISSION_REASONS:
        biz.detail("热榜自动订阅未提交：命中自动订阅策略", subject_id=subject_id, tmdb_id=tmdb_id, 原因=sub_detail)
        return bool(sub_ok), str(sub_detail)
    if sub_ok:
        biz.ok("✅ 热榜订阅创建成功", subject_id=subject_id, tmdb_id=tmdb_id, media_type=media_type, name=name[:60] or None)
        return True, "ok"
    biz.warn(
        "⚠️ 热榜订阅创建失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        subject_id=subject_id,
        tmdb_id=tmdb_id,
        detail=str(sub_detail or "")[:120] or None,
    )
    return False, f"mediahelp_failed:{sub_detail}"
