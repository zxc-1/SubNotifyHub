"""Pre-resolve module for TMDB recognition.

This module handles the pre-resolution stage (Stage-④ pre-resolve):
- Extract explicit TMDB IDs from filenames/hints
- Extract IMDb IDs and lookup via TMDB /find
- Validate title-fingerprint cache hits
- Validate weak cached mappings
- Validate global TV series cache

Extracted from tmdb_lookup.py for better maintainability.
"""

from __future__ import annotations

import re
from dataclasses import asdict
from importlib import import_module
from typing import Any, Dict, List, Optional, Tuple

from core.bool_flags import parse_bool_flag
from core.exceptions import build_degraded_context
from core.log_helper import log_helper
from core.logging import get_biz_logger_adapter

from .cache_validation import should_disable_bad_mapping
from .ports_access import tmdb
from .pre_resolve_cache import (
    _build_series_keys,
    _build_title_cache_result,
    _disable_bad_series_mapping,
    _disable_bad_title_cache_mapping,
    _fetch_series_cache_candidate,
    _fetch_title_cache_candidate,
    _find_best_series_mapping,
    _find_title_cache_mapping,
    _series_cache_match_ok,
    _should_check_series_cache,
    _title_cache_fingerprints,
    _title_cache_prefer_media_type,
)
from .pre_resolve_support import CandidateShim

logger = get_biz_logger_adapter(__name__)


def _safe_int_zero(value: Any) -> int:
    if value in (None, "") or isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _safe_float_zero(value: Any) -> float:
    if value in (None, "") or isinstance(value, bool):
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


@log_helper
def _warn_pre_resolve(
    message: str,
    *,
    site: str,
    reason: str,
    exc_info: Any = False,
    **kwargs: Any,
) -> None:
    logger.warn_once(
        message,
        key=f"share_resolver.pre_resolve:{reason}",
        site=site,
        reason=reason,
        degraded=asdict(
            build_degraded_context(
                source=site,
                reason=reason,
                recovered_by="share_resolver.pre_resolve.warn_once",
                impact_scope="share_resolver_pre_resolve",
            )
        ),
        exc_info=exc_info,
        **kwargs,
    )


def _pre_resolve_support_module():
    return import_module("application.usecases.share_resolver.pre_resolve_support")


def extract_explicit_tmdb_id(
    sources: List[str],
    tmdb_explicit_re: re.Pattern,
    tmdb_matcher: Any,
) -> Tuple[Optional[int], bool]:
    return _pre_resolve_support_module().extract_explicit_tmdb_id(sources, tmdb_explicit_re, tmdb_matcher)


def extract_imdb_id(
    sources: List[str],
    tmdb_matcher: Any,
) -> Optional[str]:
    return _pre_resolve_support_module().extract_imdb_id(sources, tmdb_matcher)


def determine_media_type_preference(
    season_hint_eff: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
    hints2: List[str],
    tmdb_matcher: Any,
) -> str:
    return _pre_resolve_support_module().determine_media_type_preference(
        season_hint_eff=season_hint_eff,
        tvish=tvish,
        vc_reliable=vc_reliable,
        video_count=video_count,
        hints2=hints2,
        tmdb_matcher=tmdb_matcher,
    )


def _derive_title_year_from_evidence_without_tmdbid(
    share_title: str,
    hint_name: str,
    filename: str,
    dir_path: List[str],
    hints2: List[str],
    tmdb_explicit_re: re.Pattern,
    tmdb_matcher: Any,
) -> Tuple[str, Optional[int]]:
    return _pre_resolve_support_module()._derive_title_year_from_evidence_without_tmdbid(
        share_title=share_title,
        hint_name=hint_name,
        filename=filename,
        dir_path=dir_path,
        hints2=hints2,
        tmdb_explicit_re=tmdb_explicit_re,
        tmdb_matcher=tmdb_matcher,
    )


async def _validate_explicit_tmdb_id(
    explicit_tid: int,
    explicit_is_explicit: bool,
    q_title: str,
    q_year: Optional[int],
    prefer_mt: str,
    evidence_tvish: bool,
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    return await _pre_resolve_support_module()._validate_explicit_tmdb_id(
        explicit_tid=explicit_tid,
        explicit_is_explicit=explicit_is_explicit,
        q_title=q_title,
        q_year=q_year,
        prefer_mt=prefer_mt,
        evidence_tvish=evidence_tvish,
        tmdb_matcher=tmdb_matcher,
        decision_trace=decision_trace,
    )


async def _resolve_from_imdb_id(
    imdb_id: str,
    q_title: str,
    q_year: Optional[int],
    used_season: Optional[int],
    prefer_mt: str,
    strong_tv_evidence: bool,
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    return await _pre_resolve_support_module()._resolve_from_imdb_id(
        imdb_id=imdb_id,
        q_title=q_title,
        q_year=q_year,
        used_season=used_season,
        prefer_mt=prefer_mt,
        strong_tv_evidence=strong_tv_evidence,
        tmdb_matcher=tmdb_matcher,
        decision_trace=decision_trace,
    )


def _build_pre_resolve_sources(
    *,
    filename: str,
    hint_name: str,
    share_title: str,
    dir_path: List[str],
    hints2: List[str],
) -> Tuple[List[str], List[str]]:
    return _pre_resolve_support_module()._build_pre_resolve_sources(
        filename=filename,
        hint_name=hint_name,
        share_title=share_title,
        dir_path=dir_path,
        hints2=hints2,
    )


def _has_strong_tv_evidence(
    *,
    used_season: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
) -> bool:
    return _pre_resolve_support_module()._has_strong_tv_evidence(
        used_season=used_season,
        tvish=tvish,
        vc_reliable=vc_reliable,
        video_count=video_count,
    )


def _has_tvish_evidence(
    *,
    used_season: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
    hints2: List[str],
    tmdb_matcher: Any,
) -> bool:
    return _pre_resolve_support_module()._has_tvish_evidence(
        used_season=used_season,
        tvish=tvish,
        vc_reliable=vc_reliable,
        video_count=video_count,
        hints2=hints2,
        tmdb_matcher=tmdb_matcher,
    )


def _recover_explicit_query_title(
    *,
    explicit_tid: Optional[int],
    q_title: str,
    q_year: Optional[int],
    share_title: str,
    hint_name: str,
    filename: str,
    dir_path: List[str],
    hints2: List[str],
    tmdb_explicit_re: re.Pattern,
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Tuple[Optional[int], str, Optional[int]]:
    return _pre_resolve_support_module()._recover_explicit_query_title(
        explicit_tid=explicit_tid,
        q_title=q_title,
        q_year=q_year,
        share_title=share_title,
        hint_name=hint_name,
        filename=filename,
        dir_path=dir_path,
        hints2=hints2,
        tmdb_explicit_re=tmdb_explicit_re,
        tmdb_matcher=tmdb_matcher,
        decision_trace=decision_trace,
    )


async def _maybe_seed_explicit_tmdb_id(
    *,
    explicit_tid: Optional[int],
    explicit_is_explicit: bool,
    q_title: str,
    q_year: Optional[int],
    prefer_mt: str,
    used_season: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
    hints2: List[str],
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    return await _pre_resolve_support_module()._maybe_seed_explicit_tmdb_id(
        explicit_tid=explicit_tid,
        explicit_is_explicit=explicit_is_explicit,
        q_title=q_title,
        q_year=q_year,
        prefer_mt=prefer_mt,
        used_season=used_season,
        tvish=tvish,
        vc_reliable=vc_reliable,
        video_count=video_count,
        hints2=hints2,
        tmdb_matcher=tmdb_matcher,
        decision_trace=decision_trace,
    )


async def _maybe_seed_imdb_id(
    *,
    sources_trusted: List[str],
    q_title: str,
    q_year: Optional[int],
    used_season: Optional[int],
    prefer_mt: str,
    strong_tv: bool,
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    return await _pre_resolve_support_module()._maybe_seed_imdb_id(
        sources_trusted=sources_trusted,
        q_title=q_title,
        q_year=q_year,
        used_season=used_season,
        prefer_mt=prefer_mt,
        strong_tv=strong_tv,
        tmdb_matcher=tmdb_matcher,
        decision_trace=decision_trace,
    )


async def _resolve_from_title_cache(
    q_title: str,
    q_year: Optional[int],
    used_season: Optional[int],
    prefer_mt: str,
    strong_tv: bool,
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
    force_mt: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[int], Optional[str]]:
    """Resolve from title-fingerprint cache.

    Returns:
        Tuple of (result_dict, cached_fp_tid, cached_fp)
    """

    def _trace(x: str) -> None:
        if isinstance(decision_trace, list):
            decision_trace.append(x)

    if not q_title:
        return None, None, None

    forced_mt = str(force_mt or "").strip().lower()
    if forced_mt not in {"movie", "tv"}:
        forced_mt = ""
    prefer_mt0 = forced_mt or _title_cache_prefer_media_type(used_season, strong_tv)
    fps = _title_cache_fingerprints(q_title, q_year, used_season, prefer_mt0, tmdb_matcher)
    cached_fp_map, cached_fp, cached_fp_tid = await _find_title_cache_mapping(
        fps,
        prefer_mt=prefer_mt0,
        strong_tv=strong_tv,
        force_mt=forced_mt or None,
        decision_trace=decision_trace,
    )

    cand = await _fetch_title_cache_candidate(
        cached_fp_tid,
        cached_fp_map,
        prefer_mt=prefer_mt,
        tmdb_matcher=tmdb_matcher,
    )
    if not cand or not cached_fp_tid:
        return None, cached_fp_tid, cached_fp

    result = _build_title_cache_result(
        cached_fp_tid=cached_fp_tid,
        cand=cand,
        q_title=q_title,
        q_year=q_year,
        used_season=used_season,
        prefer_mt=prefer_mt,
        tmdb_matcher=tmdb_matcher,
    )
    if result:
        _trace("pre:title_cache")
        return result, cached_fp_tid, cached_fp

    s2, _cov2, _ = tmdb_matcher.score_candidate_meta(q_title, q_year, cand)
    if should_disable_bad_mapping(float(s2)):
        await _disable_bad_title_cache_mapping(
            cached_fp=cached_fp or "",
            cached_fp_map=cached_fp_map,
            prefer_mt=prefer_mt,
            decision_trace=decision_trace,
        )

    return None, cached_fp_tid, cached_fp


def _append_decision_trace(decision_trace: Optional[List[str]], item: str) -> None:
    if isinstance(decision_trace, list):
        decision_trace.append(item)


def _weak_cache_tmdb_id(cached_weak: Dict[str, Any]) -> Optional[int]:
    try:
        raw = cached_weak.get("tmdb_id")
        if isinstance(raw, bool):
            return None
        tid = int(raw or 0)
    except (TypeError, ValueError):
        _warn_pre_resolve(
            f"⚠️ 非关键异常已忽略：cached weak tid 转换失败（已忽略） - 原始值={cached_weak.get('tmdb_id')!r}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.pre_resolve._resolve_from_weak_cache.parse_tmdb_id",
            reason="cached_weak_tid_parse_failed",
        )
        return None
    return tid if tid > 0 else None


def _weak_cache_media_type_mismatch(
    cached_weak: Dict[str, Any],
    prefer_mt: str,
    decision_trace: Optional[List[str]],
) -> bool:
    prefer_mt0 = str(prefer_mt or "").strip().lower()
    cached_mt0 = str((cached_weak or {}).get("media_type") or "").strip().lower()
    mismatch = prefer_mt0 in {"movie", "tv"} and cached_mt0 in {"movie", "tv"} and cached_mt0 != prefer_mt0
    if mismatch:
        _append_decision_trace(decision_trace, "pre:cache_weak_skip_mt_mismatch")
    return mismatch


async def _fetch_weak_cache_detail(_cid: int, prefer_mt: str, tmdb_matcher: Any) -> Optional[Dict[str, Any]]:
    try:
        detail = await tmdb_matcher.fetch_tmdb_detail(_cid, prefer_media_type=prefer_mt)
    except Exception:
        _warn_pre_resolve(
            f"⚠️ 非关键异常已忽略：cached weak 详情获取失败（已忽略） - tmdb_id={_cid}, prefer_mt={prefer_mt}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.pre_resolve._resolve_from_weak_cache.fetch_tmdb_detail",
            reason="cached_weak_detail_failed",
            exc_info=True,
        )
        return None
    return detail if isinstance(detail, dict) else None


def _filter_weak_cache_detail_media_type(
    detail: Optional[Dict[str, Any]],
    prefer_mt: str,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    prefer_mt0 = str(prefer_mt or "").strip().lower()
    if detail and prefer_mt0 in {"movie", "tv"} and str(detail.get("media_type") or "").strip().lower() != prefer_mt0:
        _append_decision_trace(decision_trace, "pre:cache_weak_reject_mt_mismatch")
        return None
    return detail


def _weak_cache_candidate(_cid: int, detail: Optional[Dict[str, Any]], prefer_mt: str) -> Optional[CandidateShim]:
    if not (detail and str(detail.get("title") or "").strip()):
        return None
    return CandidateShim(
        tmdb_id=_cid,
        media_type=str(detail.get("media_type") or prefer_mt),
        title=str(detail.get("title") or "").strip(),
        year=detail.get("year"),
        rating=_safe_float_zero(detail.get("rating")),
        vote_count=_safe_int_zero(detail.get("vote_count")),
        score=1.0,
        extra=detail,
    )


def _build_weak_cache_result(
    cand: CandidateShim,
    *,
    score: float,
    q_title: str,
    q_year: Optional[int],
    used_season: Optional[int],
    cached_fp_tid: Optional[int],
) -> Dict[str, Any]:
    return {
        "picked": {
            "tmdb_id": cand.tmdb_id,
            "title": cand.title,
            "year": cand.year,
            "media_type": cand.media_type,
            "score": float(score),
        },
        "from_source": "cache_weak_validated",
        "used_mt": str(cand.media_type or ""),
        "used_title": q_title,
        "used_year": q_year,
        "used_season": used_season,
        "cached_fp_tid": cached_fp_tid,
    }


async def _resolve_from_weak_cache(
    cached_weak: Dict[str, Any],
    q_title: str,
    q_year: Optional[int],
    used_season: Optional[int],
    prefer_mt: str,
    cached_fp_tid: Optional[int],
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    """Validate and resolve from weak cached mapping.

    Returns:
        Result dict with 'picked' if valid, None otherwise
    """

    if not (cached_weak and cached_weak.get("tmdb_id") and q_title):
        return None

    _cid = _weak_cache_tmdb_id(cached_weak)
    if _cid is None:
        return None

    if _weak_cache_media_type_mismatch(cached_weak, prefer_mt, decision_trace):
        return None

    detail = await _fetch_weak_cache_detail(_cid, prefer_mt, tmdb_matcher)
    detail = _filter_weak_cache_detail_media_type(detail, prefer_mt, decision_trace)
    cand = _weak_cache_candidate(_cid, detail, prefer_mt)
    if cand is None:
        return None

    score = tmdb_matcher.score_candidate(q_title, q_year, cand)
    if float(score) >= 0.82:
        _append_decision_trace(decision_trace, "pre:cache_weak_validated")
        return _build_weak_cache_result(
            cand,
            score=float(score),
            q_title=q_title,
            q_year=q_year,
            used_season=used_season,
            cached_fp_tid=cached_fp_tid,
        )

    return None


async def _resolve_from_series_cache(
    q_title: str,
    q_year: Optional[int],
    used_season: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
    share_title: str,
    hint_name: str,
    filename: str,
    dir_path: List[str],
    hints2: List[str],
    cached_fp_tid: Optional[int],
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    """Resolve from global TV series cache.

    Returns:
        Result dict with 'picked' if valid, None otherwise
    """

    def _trace(x: str) -> None:
        if isinstance(decision_trace, list):
            decision_trace.append(x)

    if not _should_check_series_cache(q_title, used_season, tvish, vc_reliable, video_count):
        return None

    series_keys = _build_series_keys(
        q_title=q_title,
        q_year=q_year,
        share_title=share_title,
        hint_name=hint_name,
        filename=filename,
        dir_path=dir_path,
        hints2=hints2,
        tmdb_matcher=tmdb_matcher,
    )

    try:
        best_map, best_sk = await _find_best_series_mapping(series_keys)
    except Exception:
        _warn_pre_resolve(
            "series cache mapping 查询失败，已跳过 series cache 分支。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            site="share_resolver.pre_resolve._resolve_from_series_cache.find_mapping",
            reason="series_cache_resolve_failed",
            exc_info=True,
        )
        return None

    try:
        mid, cand = await _fetch_series_cache_candidate(best_map, tmdb_matcher=tmdb_matcher)
    except Exception:
        _warn_pre_resolve(
            "series cache 详情获取失败，已跳过 series cache 分支。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            site="share_resolver.pre_resolve._resolve_from_series_cache.fetch_tmdb_detail",
            reason="series_cache_detail_failed",
            exc_info=True,
        )
        return None

    if not (mid and cand):
        return None

    ok, score, coverage = _series_cache_match_ok(
        q_title=q_title,
        q_year=q_year,
        cand=cand,
        tmdb_matcher=tmdb_matcher,
    )
    if ok:
        _trace("pre:series_cache")
        cand_title = getattr(cand, "title", "")
        cand_year = getattr(cand, "year", None)
        return {
            "picked": {
                "tmdb_id": mid,
                "title": cand_title,
                "year": cand_year,
                "media_type": "tv",
                "score": float(score),
                "coverage": float(coverage),
            },
            "from_source": "series_cache",
            "used_mt": "tv",
            "used_title": q_title,
            "used_year": q_year,
            "used_season": used_season,
            "cached_fp_tid": cached_fp_tid,
        }

    try:
        await _disable_bad_series_mapping(best_sk=best_sk, decision_trace=decision_trace)
    except Exception:
        _warn_pre_resolve(
            "series cache 坏映射禁用失败，已跳过清理并继续后续解析。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            site="share_resolver.pre_resolve._resolve_from_series_cache.disable_bad_mapping",
            reason="series_cache_resolve_failed",
            exc_info=True,
        )

    return None


async def pre_resolve_from_names_and_caches(
    *,
    q_title: str,
    q_year: Optional[int],
    season_hint_eff: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
    hints2: List[str],
    filename: str,
    hint_name: str,
    share_title: str,
    dir_path: List[str],
    force_mt: Optional[str] = None,
    cached_weak: Optional[Dict[str, Any]] = None,
    decision_trace: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Stage-④ pre-resolve: external ids + learned caches + explicit ids in names.

    Returns dict:
      - picked: dict|None
      - from_source: str|None
      - used_mt/used_title/used_year/used_season
      - cached_fp_tid: Optional[int]  (for boosting later search)
      - seed_candidates: List[Dict]

    This function performs TMDB IO for validation, but does NOT write to DB.
    """
    from domain.utils.patterns import TMDB_EXPLICIT_RE
    from ports.settings_provider import get_settings

    def _trace(x: str) -> None:
        if isinstance(decision_trace, list):
            decision_trace.append(x)

    m = tmdb()
    seed_candidates: List[Dict[str, Any]] = []

    q_title = str(q_title or "").strip()
    q_year0: Optional[int] = int(q_year) if isinstance(q_year, int) else None

    # Determine media type preference
    forced_mt = str(force_mt or "").strip().lower()
    if forced_mt not in {"movie", "tv"}:
        forced_mt = ""
    prefer_mt = forced_mt or determine_media_type_preference(season_hint_eff, tvish, vc_reliable, video_count, hints2, m)

    used_season: Optional[int] = int(season_hint_eff) if season_hint_eff is not None else None

    sources_all, sources_trusted = _build_pre_resolve_sources(
        filename=filename,
        hint_name=hint_name,
        share_title=share_title,
        dir_path=dir_path,
        hints2=hints2,
    )

    # A) Extract explicit TMDB ID
    explicit_tid, explicit_is_explicit = extract_explicit_tmdb_id(sources_all, TMDB_EXPLICIT_RE, m)

    explicit_tid, q_title, q_year0 = _recover_explicit_query_title(
        explicit_tid=explicit_tid,
        q_title=q_title,
        q_year=q_year0,
        share_title=share_title,
        hint_name=hint_name,
        filename=filename,
        dir_path=dir_path,
        hints2=hints2,
        tmdb_explicit_re=TMDB_EXPLICIT_RE,
        tmdb_matcher=m,
        decision_trace=decision_trace,
    )

    seed = await _maybe_seed_explicit_tmdb_id(
        explicit_tid=explicit_tid,
        explicit_is_explicit=explicit_is_explicit,
        q_title=q_title,
        q_year=q_year0,
        prefer_mt=prefer_mt,
        used_season=used_season,
        tvish=tvish,
        vc_reliable=vc_reliable,
        video_count=video_count,
        hints2=hints2,
        tmdb_matcher=m,
        decision_trace=decision_trace,
    )
    if seed:
        seed_candidates.append(seed)

    # B) Title-fingerprint cache（学习缓存：title_tmdb_map）
    strong_tv = _has_strong_tv_evidence(
        used_season=used_season,
        tvish=tvish,
        vc_reliable=vc_reliable,
        video_count=video_count,
    )

    result, cached_fp_tid, cached_fp = await _resolve_from_title_cache(
        q_title, q_year0, used_season, prefer_mt, strong_tv, m, decision_trace, force_mt=forced_mt or None
    )
    if result:
        return result

    # C) Global TV series cache（学习缓存：series_tmdb_map）
    result = await _resolve_from_series_cache(
        q_title,
        q_year0,
        used_season,
        tvish,
        vc_reliable,
        video_count,
        share_title,
        hint_name,
        filename,
        dir_path,
        hints2,
        cached_fp_tid,
        m,
        decision_trace,
    )
    if result:
        return result

    # D) Validate weak cached mapping（弱缓存：用于轻量命中，但不应覆盖学习缓存）
    result = await _resolve_from_weak_cache(cached_weak, q_title, q_year0, used_season, prefer_mt, cached_fp_tid, m, decision_trace)
    if result:
        return result

    # E) External IDs（IMDb）-> TMDB /find（只作为 seed，不做强绑定）
    s = get_settings()
    if parse_bool_flag(getattr(s, "TMDB_ENABLE_EXTERNAL_ID_FIND", True), default=True):
        seed = await _maybe_seed_imdb_id(
            sources_trusted=sources_trusted,
            q_title=q_title,
            q_year=q_year0,
            used_season=used_season,
            prefer_mt=prefer_mt,
            strong_tv=strong_tv,
            tmdb_matcher=m,
            decision_trace=decision_trace,
        )
        if seed:
            seed_candidates.append(seed)

    # No match found - return for search stage
    return {
        "picked": None,
        "from_source": None,
        "used_mt": prefer_mt,
        "used_title": q_title,
        "used_year": q_year0,
        "used_season": used_season,
        "cached_fp_tid": cached_fp_tid,
        "seed_candidates": seed_candidates,
    }
