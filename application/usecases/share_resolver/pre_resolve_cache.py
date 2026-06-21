"""Cache helper utilities for pre-resolve stage."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger_adapter

from .cache_validation import (
    check_media_type_consistency,
    validate_series_cache_hit,
    validate_title_cache_hit,
)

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


def _coerce_cached_tmdb_id(value: Any, *, label: str) -> Optional[int]:
    """Best-effort convert cached TMDB ID to int."""
    try:
        tid = int(value or 0)
    except Exception:
        logger.warn_once(f"⚠️ 非关键异常已忽略：{label} 转换失败（已忽略） - 原始值={value!r}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")
        return None
    return tid if tid > 0 else None


def _title_cache_prefer_media_type(
    used_season: Optional[int],
    strong_tv: bool,
) -> str:
    """Determine preferred media type for title-cache lookup."""
    if strong_tv or used_season is not None:
        return "tv"
    return "movie"


def _title_cache_fingerprints(
    q_title: str,
    q_year: Optional[int],
    used_season: Optional[int],
    prefer_mt: str,
    tmdb_matcher: Any,
) -> List[str]:
    """Build ordered title fingerprints for cache lookup."""
    alt_mt = "tv" if prefer_mt == "movie" else "movie"
    return [
        tmdb_matcher.make_title_fingerprint(q_title, q_year, prefer_mt, used_season),
        tmdb_matcher.make_title_fingerprint(q_title, q_year, prefer_mt, None),
        tmdb_matcher.make_title_fingerprint(q_title, q_year, alt_mt, used_season),
        tmdb_matcher.make_title_fingerprint(q_title, q_year, alt_mt, None),
    ]


async def _find_title_cache_mapping(
    fingerprints: List[str],
    *,
    prefer_mt: str,
    strong_tv: bool,
    force_mt: Optional[str] = None,
    decision_trace: Optional[List[str]],
) -> Tuple[Optional[Dict[str, Any]], str, Optional[int]]:
    """Pick the first media-type-consistent title cache mapping."""
    from .repo import get_title_mapping

    def _trace(x: str) -> None:
        if isinstance(decision_trace, list):
            decision_trace.append(x)

    seen_fp = set()
    for fp in fingerprints:
        if not fp or fp in seen_fp:
            continue
        seen_fp.add(fp)

        mp = await asyncio.to_thread(get_title_mapping, fp)
        if not (mp and mp.get("tmdb_id")):
            continue

        mp_mt = str(mp.get("media_type") or "").strip().lower() or None
        forced_mt = str(force_mt or "").strip().lower() or None
        is_consistent, reason = check_media_type_consistency(
            evidence_media_type=forced_mt or (prefer_mt if strong_tv else None),
            cached_media_type=mp_mt,
            strong_tv_evidence=strong_tv,
        )
        if not is_consistent:
            _trace(f"pre:title_cache_reject_{reason}")
            continue

        return mp, fp, _coerce_cached_tmdb_id(mp.get("tmdb_id"), label="cached fp tid")

    return None, "", None


async def _fetch_title_cache_candidate(
    cached_fp_tid: Optional[int],
    cached_fp_map: Optional[Dict[str, Any]],
    *,
    prefer_mt: str,
    tmdb_matcher: Any,
) -> Optional[Dict[str, Any]]:
    """Fetch and normalize cached title mapping details."""
    if not (cached_fp_map and cached_fp_tid):
        return None

    prefer_media_type = str(cached_fp_map.get("media_type") or "").strip().lower() or None
    try:
        detail = await tmdb_matcher.fetch_tmdb_detail(int(cached_fp_tid), prefer_media_type=prefer_media_type)
    except Exception:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：cached fp 详情获取失败（已忽略） - tmdb_id={cached_fp_tid}, prefer_mt={prefer_media_type}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None

    if not (detail and str(detail.get("title") or "").strip()):
        return None

    return {
        "tmdb_id": int(cached_fp_tid),
        "media_type": str(detail.get("media_type") or (prefer_media_type or prefer_mt)),
        "title": str(detail.get("title") or "").strip(),
        "year": detail.get("year"),
        "rating": _safe_float_zero(detail.get("rating")),
        "vote_count": _safe_int_zero(detail.get("vote_count")),
        "detail": detail,
    }


def _build_title_cache_result(
    *,
    cached_fp_tid: int,
    cand: Dict[str, Any],
    q_title: str,
    q_year: Optional[int],
    used_season: Optional[int],
    prefer_mt: str,
    tmdb_matcher: Any,
) -> Optional[Dict[str, Any]]:
    """Validate title-cache candidate and build result payload."""
    s2, cov2, _ = tmdb_matcher.score_candidate_meta(
        q_title,
        q_year,
        type("TitleCacheCandidate", (), {**cand, "extra": cand.get("detail")})(),
    )
    is_valid, _rejection_reason = validate_title_cache_hit(
        confidence=float(s2),
        coverage=float(cov2),
        query_year=q_year,
        cached_year=cand.get("year"),
    )
    if not is_valid:
        return None

    return {
        "picked": {
            "tmdb_id": int(cached_fp_tid),
            "title": str(cand.get("title") or ""),
            "year": cand.get("year"),
            "media_type": str(cand.get("media_type") or ""),
            "score": float(s2),
            "coverage": float(cov2),
        },
        "from_source": "title_cache",
        "used_mt": str(cand.get("media_type") or prefer_mt),
        "used_title": q_title,
        "used_year": q_year,
        "used_season": used_season,
        "cached_fp_tid": cached_fp_tid,
    }


async def _disable_bad_title_cache_mapping(
    *,
    cached_fp: str,
    cached_fp_map: Optional[Dict[str, Any]],
    prefer_mt: str,
    decision_trace: Optional[List[str]],
) -> None:
    """Disable a title cache entry that no longer validates."""
    from .repo import upsert_title_mapping

    def _trace(x: str) -> None:
        if isinstance(decision_trace, list):
            decision_trace.append(x)

    if not cached_fp:
        return

    try:
        _trace("pre:title_cache_disable_bad")
        await asyncio.to_thread(
            upsert_title_mapping,
            fp=str(cached_fp),
            tmdb_id=0,
            media_type=str((cached_fp_map or {}).get("media_type") or prefer_mt or "movie"),
            title="",
            year=None,
            season=None,
            confidence=0.0,
            source="disabled_bad",
        )
    except Exception as e:
        logger.warn_once("disable bad title mapping 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


def _should_check_series_cache(
    q_title: str,
    used_season: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
) -> bool:
    """Whether series cache lookup is applicable."""
    return bool(q_title and (used_season is not None or tvish or (vc_reliable and _safe_int_zero(video_count) >= 6)))


def _build_series_keys(
    *,
    q_title: str,
    q_year: Optional[int],
    share_title: str,
    hint_name: str,
    filename: str,
    dir_path: List[str],
    hints2: List[str],
    tmdb_matcher: Any,
) -> List[str]:
    """Build ordered global series-cache keys from trusted title evidence."""
    series_keys: List[str] = []
    seen_sk = set()
    sources = [q_title, share_title, hint_name, filename, *(dir_path or []), *(hints2 or [])]

    for src in sources:
        t0, y0, _ = tmdb_matcher.parse_title_year_from_filename(str(src or ""))
        if not t0:
            continue
        for sk in tmdb_matcher.make_series_fingerprints(t0, y0 or q_year):
            if sk and sk not in seen_sk:
                seen_sk.add(sk)
                series_keys.append(sk)
        if len(series_keys) >= 10:
            break

    return series_keys


async def _find_best_series_mapping(
    series_keys: List[str],
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Pick the highest-ranked series mapping from cache."""
    from .repo import get_series_mapping

    best_map: Optional[Dict[str, Any]] = None
    best_sk: Optional[str] = None
    best_rank = (-1.0, -1, -1)

    for sk in series_keys:
        sm = await asyncio.to_thread(get_series_mapping, sk)
        if not (sm and sm.get("tmdb_id")):
            continue
        conf = float(sm.get("confidence") or 0.0)
        hc = int(sm.get("hit_count") or 0)
        upd = int(sm.get("updated_at") or 0)
        rank = (conf, hc, upd)
        if rank > best_rank:
            best_rank = rank
            best_map = sm
            best_sk = str(sk)

    return best_map, best_sk


async def _fetch_series_cache_candidate(
    best_map: Optional[Dict[str, Any]],
    *,
    tmdb_matcher: Any,
) -> Tuple[Optional[int], Optional[Dict[str, Any]]]:
    """Fetch series mapping detail and normalize it."""
    mid = _coerce_cached_tmdb_id((best_map or {}).get("tmdb_id"), label="series cache tid")
    if not mid:
        return None, None

    detail = await tmdb_matcher.fetch_tmdb_detail(mid, prefer_media_type="tv")
    if not (detail and str(detail.get("title") or "").strip()):
        return mid, None

    return mid, {
        "tmdb_id": mid,
        "media_type": str(detail.get("media_type") or "tv"),
        "title": str(detail.get("title") or "").strip(),
        "year": detail.get("year"),
        "rating": _safe_float_zero(detail.get("rating")),
        "vote_count": _safe_int_zero(detail.get("vote_count")),
        "detail": detail,
    }


def _series_cache_match_ok(
    *,
    q_title: str,
    q_year: Optional[int],
    cand: Dict[str, Any],
    tmdb_matcher: Any,
) -> Tuple[bool, float, float]:
    """Validate series cache candidate with short-title safeguards."""
    s3, cov3, _ = tmdb_matcher.score_candidate_meta(
        q_title,
        q_year,
        type("SeriesCacheCandidate", (), {**cand, "extra": cand.get("detail")})(),
    )
    short = len(tmdb_matcher.normalize_title(str(q_title).lower().strip())) <= 6
    is_valid, _rejection_reason = validate_series_cache_hit(
        confidence=float(s3) if not short else float(s3),
        query_year=q_year,
        cached_year=cand.get("year"),
    )

    ok = is_valid and (float(cov3) >= (0.85 if short else 0.60))
    if short and float(s3) < 0.90:
        ok = False
    elif (not short) and float(s3) < 0.80:
        ok = False

    return ok, float(s3), float(cov3)


async def _disable_bad_series_mapping(
    *,
    best_sk: Optional[str],
    decision_trace: Optional[List[str]],
) -> None:
    """Disable a stale or invalid series mapping."""
    from .repo import upsert_series_mapping

    def _trace(x: str) -> None:
        if isinstance(decision_trace, list):
            decision_trace.append(x)

    if not best_sk:
        return

    try:
        _trace("pre:series_cache_disable_bad")
        await asyncio.to_thread(
            upsert_series_mapping,
            sk=str(best_sk),
            tmdb_id=0,
            media_type="tv",
            title="",
            year=None,
            confidence=0.0,
            source="disabled_bad",
        )
    except Exception as e:
        logger.warn_once("disable bad series mapping 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
