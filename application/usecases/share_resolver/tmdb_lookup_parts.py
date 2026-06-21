"""Flow helpers for staged TMDB candidate building."""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Dict, List, Optional, cast

from core.logging import get_biz_logger_adapter

from .alias_matching import has_cjk_text
from .candidate_merge_parts import (
    apply_evidence_fusion,
    apply_sequel_penalty,
    apply_title_cache_bias,
    apply_year_affinity_bias,
    attach_top1_support,
    compute_top1_consensus,
    inject_seeds,
    merge_candidates,
    sort_by_fused_score,
)
from .episode_scoring import enrich_episode_scores, normalize_episode_set
from .flow_types import build_tmdb_candidate_payload
from .hint_selection import (
    compute_adaptive_hint_budget,
    extract_strict_year,
    pick_primary_hint,
    select_hints,
    should_force_stage_b,
)
from .hint_selection import (
    has_main_hint as _has_main_hint,
)
from .ports_access import tmdb
from .pre_resolve_support import CandidateShim
from .search_cache import get_search_cache
from .sequel_detection import compute_sequel_mismatch_penalty
from .title_alias import boost_candidates_with_aliases as _boost_with_aliases
from .tmdb_stage_a import decide_stage_b, run_stage_a
from .tmdb_stage_b import dedupe_stage_b_hints, locked_pack_from_gmap, run_stage_b
from .ui_filter import filter_for_ui

biz = get_biz_logger_adapter(__name__)
logger = get_biz_logger_adapter(__name__)


def _safe_positive_int(value: Any) -> int | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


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


def _normalize_seed_candidates(
    *,
    seed_candidates: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Normalize incoming seed payloads without spending TMDB detail budget."""
    seeds: List[Dict[str, Any]] = []
    for item in seed_candidates or []:
        if isinstance(item, dict) and _safe_positive_int(item.get("tmdb_id")) is not None:
            seeds.append(dict(item))
    return seeds


def _gmap_contains_tmdb_id(
    *,
    gmap: Dict[str, Dict[str, Any]],
    tmdb_id: Optional[int],
) -> bool:
    """Check whether stage guesses already cover the cached TMDB id."""
    target = _safe_positive_int(tmdb_id)
    if target is None:
        return False
    for guess in (gmap or {}).values():
        if _guess_contains_tmdb_id(guess=guess, target=target):
            return True
    return False


def _guess_contains_tmdb_id(*, guess: Any, target: int) -> bool:
    if not isinstance(guess, dict):
        return False
    if _tmdb_id_matches(payload=guess, target=target):
        return True
    if _tmdb_id_matches(payload=guess.get("picked"), target=target):
        return True
    return any(_tmdb_id_matches(payload=candidate, target=target) for candidate in guess.get("candidates") or [])


def _tmdb_id_matches(*, payload: Any, target: int) -> bool:
    if not isinstance(payload, dict):
        return False
    try:
        return _safe_positive_int(payload.get("tmdb_id")) == target
    except (TypeError, ValueError):
        return False


async def _append_cached_fp_seed_if_needed(
    *,
    cached_fp_tid: Optional[int],
    force_mt: Optional[str],
    q_title: str,
    q_year: Optional[int],
    seeds: List[Dict[str, Any]],
    gmap: Dict[str, Dict[str, Any]],
    tmdb_matcher: Any,
) -> List[Dict[str, Any]]:
    """Promote cached title mapping only when merge still needs that seed."""
    try:
        cached_tid = _safe_positive_int(cached_fp_tid)
        if cached_tid is None:
            return seeds
        if any(_safe_positive_int(item.get("tmdb_id")) == cached_tid for item in seeds if isinstance(item, dict)):
            return seeds
        if _gmap_contains_tmdb_id(gmap=gmap, tmdb_id=cached_fp_tid):
            return seeds

        prefer_mt = str(force_mt or "").strip().lower() or None
        try:
            detail = await tmdb_matcher.fetch_tmdb_detail(cached_tid, prefer_media_type=prefer_mt)
        except (ValueError, TypeError, KeyError, OSError, asyncio.TimeoutError):
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：cached fp tid seed 详情获取失败（已忽略） - tmdb_id={cached_fp_tid}, prefer_mt={prefer_mt}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
            detail = None
        if not (detail and str(detail.get("title") or "").strip()):
            return seeds

        media_type = str(detail.get("media_type") or (prefer_mt or "movie")).strip().lower() or (prefer_mt or "movie")
        title = str(detail.get("title") or "").strip()
        year = detail.get("year")
        cand0 = CandidateShim(
            tmdb_id=cached_tid,
            media_type=media_type,
            title=title,
            year=year,
            rating=_safe_float_zero(detail.get("rating")),
            vote_count=_safe_int_zero(detail.get("vote_count")),
            score=1.0,
            extra=detail,
        )
        sc0, cov0, _ = tmdb_matcher.score_candidate_meta(str(q_title or ""), q_year, cand0)
        seeds.append(
            {
                "tmdb_id": cached_tid,
                "title": title,
                "year": year,
                "media_type": media_type,
                "score": float(sc0),
                "coverage": float(cov0),
                "vote_count": _safe_int_zero(detail.get("vote_count")),
                "rating": _safe_float_zero(detail.get("rating")),
                "_seed_reason": "title_cache_seed",
            }
        )
    except (ValueError, TypeError, KeyError, OSError, asyncio.TimeoutError) as e:
        logger.warn_once("cached_fp_tid seed 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
    return seeds


def _prepare_hint_selection(
    *,
    hints_main: List[str],
    hints_msg: List[str],
    hints_extra: List[str],
    hints2: List[str],
    q_title: str,
) -> Dict[str, Any]:
    """Select working hints and derive metadata for stage control."""
    max_hints = compute_adaptive_hint_budget(hints_main, hints_msg, hints2)
    selected_hints, hint_src = select_hints(hints_main, hints_msg, hints_extra, hints2, q_title, max_hints)
    main_hints = [hint for hint in selected_hints if hint_src.get(hint) == "main"]
    strict_year = extract_strict_year(main_hints)
    return {
        "selected_hints": selected_hints,
        "hint_src": hint_src,
        "strict_year": strict_year,
        "bilingual_main": should_force_stage_b(hints_main, hints_msg, str(q_title or ""), hint_src),
        "has_main_hint": _has_main_hint(hint_src),
        "primary_hint": pick_primary_hint(selected_hints, hint_src, strict_year),
    }


def _finalize_selected_hints(
    *,
    selected_hints: List[str],
    primary_hint: str,
    gmap: Dict[str, Dict[str, Any]],
) -> List[str]:
    """Keep only hints with guess payloads and order primary first."""
    selected_hints = [hint for hint in selected_hints if hint in gmap]
    if primary_hint and primary_hint in gmap:
        return [primary_hint] + [hint for hint in selected_hints if hint != primary_hint]
    return selected_hints


def _extract_used_match_context(
    *,
    selected_hints: List[str],
    gmap: Dict[str, Dict[str, Any]],
    season_hint_eff: Optional[int],
    force_mt: Optional[str],
) -> tuple[Optional[int], str, Optional[int], str]:
    """Extract used season/title/year/media_type from guessed hints."""
    used_season: Optional[int] = season_hint_eff
    used_title = ""
    used_year = None
    used_mt = force_mt or ""
    for hint in selected_hints:
        guess = gmap.get(hint) or {}
        if guess.get("season") is not None and used_season is None:
            try:
                used_season = int(guess.get("season"))
            except (ValueError, TypeError):
                pass
        if (not used_title) and guess.get("title"):
            used_title = str(guess.get("title") or "")
            used_year = guess.get("year")
            used_mt = str(guess.get("media_type") or used_mt)
    return used_season, used_title, used_year, used_mt


def _apply_force_media_type_pool(
    vals: List[Dict[str, Any]],
    force_mt: Optional[str],
) -> List[Dict[str, Any]]:
    """Prefer forced-media candidates while preserving locked entries."""
    if force_mt not in {"tv", "movie"}:
        return vals

    forced = [value for value in vals if isinstance(value, dict) and value.get("media_type") == force_mt]
    if not forced:
        return vals

    try:

        def identity(value: Dict[str, Any]) -> tuple[int, str]:
            return int(value.get("tmdb_id") or 0), str(value.get("media_type") or "").strip().lower()

        forced_keys = {identity(value) for value in forced if isinstance(value, dict)}
        for value in vals:
            if not isinstance(value, dict) or not (bool(value.get("_locked")) or bool(value.get("locked"))):
                continue
            tid, media_type = identity(value)
            key = (tid, media_type)
            if tid and key not in forced_keys:
                forced.append(value)
                forced_keys.add(key)
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：force_mt 保留锁定候选失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
    return forced


def _build_merged_candidates(
    *,
    gmap: Dict[str, Dict[str, Any]],
    selected_hints: List[str],
    hint_src: Dict[str, str],
    seeds: List[Dict[str, Any]],
    force_mt: Optional[str],
) -> List[Dict[str, Any]]:
    """Merge candidates, inject seeds, and build the first ranked pool."""
    top1_by_hint = compute_top1_consensus(gmap, hint_src)
    merged = merge_candidates(gmap, selected_hints, hint_src)
    inject_seeds(merged, seeds)
    attach_top1_support(merged, top1_by_hint, hint_src)
    apply_evidence_fusion(merged)
    return sort_by_fused_score(_apply_force_media_type_pool(list(merged.values()), force_mt))


def _apply_rank_biases(
    *,
    cands_all: List[Dict[str, Any]],
    q_title: str,
    q_year: Optional[int],
    strict_year: Optional[int],
    cached_fp_tid: Optional[int],
) -> List[Dict[str, Any]]:
    """Apply deterministic ranking biases after merge."""
    year_ref = strict_year if isinstance(strict_year, int) else q_year
    apply_year_affinity_bias(cands_all, year_ref, strict_year)
    cands_all = sort_by_fused_score(cands_all)
    apply_title_cache_bias(cands_all, cached_fp_tid)
    cands_all = sort_by_fused_score(cands_all)
    apply_sequel_penalty(cands_all, q_title, compute_sequel_mismatch_penalty)
    return sort_by_fused_score(cands_all)


def _simple_title_similarity(query: str, cand_title: str) -> float:
    """Tiny similarity helper for anime bonus logic."""
    if not query or not cand_title:
        return 0.0
    q_lower = query.lower().strip()
    c_lower = cand_title.lower().strip()
    if q_lower == c_lower:
        return 1.0
    if q_lower in c_lower or c_lower in q_lower:
        return 0.9
    q_words = set(q_lower.split())
    c_words = set(c_lower.split())
    if not q_words or not c_words:
        return 0.0
    return len(q_words & c_words) / max(len(q_words), len(c_words))


def _apply_anime_bonus(
    cands_all: List[Dict[str, Any]],
    q_title: str,
) -> List[Dict[str, Any]]:
    """Add a small bonus for animation candidates with strong title match."""
    try:
        animation_genre_id = 16
        for cand in cands_all:
            if not isinstance(cand, dict):
                continue
            genre_ids = cand.get("genre_ids", [])
            if not genre_ids or animation_genre_id not in genre_ids:
                continue
            cand_title = str(cand.get("title") or cand.get("name") or "").strip()
            if not cand_title:
                continue
            if _simple_title_similarity(q_title, cand_title) >= 0.85:
                cand["_anime_bonus"] = 0.03
                try:
                    fused = float(cand.get("_fused_score") if cand.get("_fused_score") is not None else cand.get("score") or 0.0)
                    cand["_fused_score"] = round(max(0.0, min(1.0, fused + 0.03)), 5)
                except (ValueError, TypeError):
                    pass
        return sort_by_fused_score(cands_all)
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：anime bonus 应用失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
        return cands_all


async def _apply_alias_bonus_if_needed(
    cands_all: List[Dict[str, Any]],
    q_title: str,
) -> List[Dict[str, Any]]:
    """Boost candidates with alternative titles when CJK query is present."""
    try:
        if has_cjk_text(q_title):
            await _boost_with_aliases(cands_all, q_title, boost_factor=0.02, min_similarity=0.7)
            return sort_by_fused_score(cands_all)
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：alias bonus 应用失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
    return cands_all


async def _apply_episode_scores_if_needed(
    *,
    cands_all: List[Dict[str, Any]],
    episode_set: Optional[List[int]],
    season_hint_eff: Optional[int],
    q_year: Optional[int],
    tmdb_matcher: Any,
) -> List[Dict[str, Any]]:
    """Add episode-consistency evidence when we have a multi-episode pack."""
    if not (episode_set and isinstance(episode_set, list) and season_hint_eff is not None):
        return cands_all

    local_eps = normalize_episode_set(episode_set)
    if len(local_eps) < 2:
        return cands_all

    async def _fetch_season_total(tid: int, season_no: int) -> Optional[int]:
        try:
            fn = getattr(tmdb_matcher, "fetch_tv_season_episode_count", None)
            if callable(fn):
                fetcher = cast(Callable[..., Awaitable[Any]], fn)
                value = await fetcher(int(tid), int(season_no))
                return int(value) if value not in (None, "") else None
        except Exception as e:
            logger.warn_once("fetch_tv_season_episode_count 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        try:
            detail = await tmdb_matcher.fetch_tmdb_detail(int(tid), prefer_media_type="tv")
            if isinstance(detail, dict) and detail.get("number_of_episodes"):
                return int(detail.get("number_of_episodes"))
        except Exception as e:
            logger.warn_once("tmdb_detail fallback for season total 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return None

    try:
        await enrich_episode_scores(
            candidates=cands_all,
            episode_set=local_eps,
            season_hint=int(season_hint_eff),
            query_year=q_year,
            fetch_season_total=_fetch_season_total,
        )
        return sorted(
            cands_all,
            key=lambda item: _safe_float_zero(item.get("_fused_score") if item.get("_fused_score") is not None else item.get("score")),
            reverse=True,
        )
    except Exception as e:
        logger.warn_once("episode_score fusion 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return cands_all


def _log_search_cache_stats() -> None:
    """Emit search-cache metrics when cache activity exists."""
    try:
        cache = get_search_cache()
        stats = cache.get_stats()
        hit_rate = stats.get("hit_rate", 0.0)
        if stats.get("hits", 0) + stats.get("misses", 0) > 0:
            biz.detail(
                "搜索缓存统计",
                cache_hits=stats.get("hits", 0),
                cache_misses=stats.get("misses", 0),
                cache_hit_rate=round(hit_rate, 4),
                cache_size=stats.get("size", 0),
                cache_evictions=stats.get("evictions", 0),
                cache_expirations=stats.get("expirations", 0),
            )
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：缓存统计日志记录失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")


async def build_candidate_sets_flow(
    *,
    hints_main: List[str],
    hints_msg: List[str],
    hints_extra: List[str],
    hints2: List[str],
    q_title: str,
    q_year: Optional[int],
    force_mt: Optional[str],
    season_hint_eff: Optional[int] = None,
    episode_set: Optional[List[int]] = None,
    cached_fp_tid: Optional[int] = None,
    seed_candidates: Optional[List[Dict[str, Any]]] = None,
    tmdb_factory: Any | None = None,
) -> Dict[str, Any]:
    """Run staged TMDB lookup and return ranked candidate packs."""
    force_mt = str(force_mt or "").strip().lower() or None
    factory = tmdb_factory or tmdb
    tmdb_matcher = factory()
    seeds = _normalize_seed_candidates(seed_candidates=seed_candidates)
    hint_state = _prepare_hint_selection(
        hints_main=hints_main,
        hints_msg=hints_msg,
        hints_extra=hints_extra,
        hints2=hints2,
        q_title=q_title,
    )
    gmap, locked_pack = await run_stage_a(
        primary_hint=hint_state["primary_hint"],
        force_mt=force_mt,
        hint_src=hint_state["hint_src"],
        has_main_hint=hint_state["has_main_hint"],
        season_hint_eff=season_hint_eff,
        tmdb_matcher=tmdb_matcher,
    )
    if locked_pack:
        return locked_pack

    should_run_stage_b, skip_stage_b_reason = decide_stage_b(
        primary_hint=hint_state["primary_hint"],
        gmap=gmap,
        strict_year=hint_state["strict_year"],
        q_year=q_year,
        bilingual_main=hint_state["bilingual_main"],
    )
    if should_run_stage_b:
        gmap.update(
            await run_stage_b(
                hs_b=dedupe_stage_b_hints(
                    selected_hints=hint_state["selected_hints"],
                    primary_hint=hint_state["primary_hint"],
                    tmdb_matcher=tmdb_matcher,
                ),
                force_mt=force_mt,
                tmdb_matcher=tmdb_matcher,
            )
        )

    locked_pack = locked_pack_from_gmap(
        gmap=gmap,
        hint_src=hint_state["hint_src"],
        has_main_hint=hint_state["has_main_hint"],
        force_mt=force_mt,
        season_hint_eff=season_hint_eff,
    )
    if locked_pack:
        return locked_pack

    seeds = await _append_cached_fp_seed_if_needed(
        cached_fp_tid=cached_fp_tid,
        force_mt=force_mt,
        q_title=q_title,
        q_year=q_year,
        seeds=seeds,
        gmap=gmap,
        tmdb_matcher=tmdb_matcher,
    )

    selected_hints = _finalize_selected_hints(
        selected_hints=hint_state["selected_hints"],
        primary_hint=hint_state["primary_hint"],
        gmap=gmap,
    )
    used_season, used_title, used_year, used_mt = _extract_used_match_context(
        selected_hints=selected_hints,
        gmap=gmap,
        season_hint_eff=season_hint_eff,
        force_mt=force_mt,
    )
    cands_all = _build_merged_candidates(
        gmap=gmap,
        selected_hints=selected_hints,
        hint_src=hint_state["hint_src"],
        seeds=seeds,
        force_mt=force_mt,
    )
    cands_all = _apply_rank_biases(
        cands_all=cands_all,
        q_title=q_title,
        q_year=q_year,
        strict_year=hint_state["strict_year"],
        cached_fp_tid=cached_fp_tid,
    )
    cands_all = _apply_anime_bonus(cands_all, q_title)
    cands_all = await _apply_alias_bonus_if_needed(cands_all, q_title)
    cands_all = await _apply_episode_scores_if_needed(
        cands_all=cands_all,
        episode_set=episode_set,
        season_hint_eff=season_hint_eff,
        q_year=q_year,
        tmdb_matcher=tmdb_matcher,
    )
    cands_show = filter_for_ui(cands_all)
    _log_search_cache_stats()
    return build_tmdb_candidate_payload(
        cands_all=cands_all,
        cands_show=cands_show,
        used_season=used_season,
        used_title=used_title,
        used_year=used_year,
        used_mt=used_mt,
        selected_hints=selected_hints,
        hint_src=hint_state["hint_src"],
        has_main_hint=bool(hint_state["has_main_hint"]),
        skip_stage_b_reason=str(skip_stage_b_reason or ""),
    )
