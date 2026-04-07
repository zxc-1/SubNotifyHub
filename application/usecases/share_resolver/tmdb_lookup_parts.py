"""Flow helpers for staged TMDB candidate building."""

from __future__ import annotations

import asyncio
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple, cast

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
from .scoring import _title_quality_score
from .search_cache import get_search_cache
from .sequel_detection import compute_sequel_mismatch_penalty
from .stage_strategy import check_stage_a_stability as _stage_a_stable
from .stage_strategy import normalize_hint_query_key as _hint_query_key
from .title_alias import boost_candidates_with_aliases as _boost_with_aliases
from .ui_filter import filter_for_ui

biz = get_biz_logger_adapter(__name__)
logger = get_biz_logger_adapter(__name__)


def _normalize_seed_candidates(
    *,
    seed_candidates: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Normalize incoming seed payloads without spending TMDB detail budget."""
    seeds: List[Dict[str, Any]] = []
    try:
        for item in seed_candidates or []:
            if isinstance(item, dict) and int(item.get("tmdb_id") or 0) > 0:
                seeds.append(dict(item))
    except (ValueError, TypeError, KeyError):
        logger.warn_once("⚠️ 非关键异常已忽略：seed candidates 处理失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")
        return []
    return seeds


def _gmap_contains_tmdb_id(
    *,
    gmap: Dict[str, Dict[str, Any]],
    tmdb_id: Optional[int],
) -> bool:
    """Check whether stage guesses already cover the cached TMDB id."""
    if not (tmdb_id and int(tmdb_id) > 0):
        return False

    target = int(tmdb_id)
    for guess in (gmap or {}).values():
        if not isinstance(guess, dict):
            continue
        try:
            if int(guess.get("tmdb_id") or 0) == target:
                return True
        except (TypeError, ValueError):
            pass

        picked = guess.get("picked")
        if isinstance(picked, dict):
            try:
                if int(picked.get("tmdb_id") or 0) == target:
                    return True
            except (TypeError, ValueError):
                pass

        for candidate in guess.get("candidates") or []:
            if not isinstance(candidate, dict):
                continue
            try:
                if int(candidate.get("tmdb_id") or 0) == target:
                    return True
            except (TypeError, ValueError):
                continue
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
        if not (cached_fp_tid and int(cached_fp_tid) > 0):
            return seeds
        if any(int(item.get("tmdb_id") or 0) == int(cached_fp_tid) for item in seeds):
            return seeds
        if _gmap_contains_tmdb_id(gmap=gmap, tmdb_id=cached_fp_tid):
            return seeds

        prefer_mt = str(force_mt or "").strip().lower() or None
        try:
            detail = await tmdb_matcher.fetch_tmdb_detail(int(cached_fp_tid), prefer_media_type=prefer_mt)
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
            tmdb_id=int(cached_fp_tid),
            media_type=media_type,
            title=title,
            year=year,
            rating=float(detail.get("rating") or 0.0),
            vote_count=int(detail.get("vote_count") or 0),
            score=1.0,
            extra=detail,
        )
        sc0, cov0, _ = tmdb_matcher.score_candidate_meta(str(q_title or ""), q_year, cand0)
        seeds.append(
            {
                "tmdb_id": int(cached_fp_tid),
                "title": title,
                "year": year,
                "media_type": media_type,
                "score": float(sc0),
                "coverage": float(cov0),
                "vote_count": int(detail.get("vote_count") or 0),
                "rating": float(detail.get("rating") or 0.0),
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


def _build_locked_pack(
    *,
    hint: str,
    guess: Dict[str, Any],
    lock_stage: str,
    hint_src: Dict[str, str],
    has_main_hint: bool,
    force_mt: Optional[str],
    season_hint_eff: Optional[int],
) -> Dict[str, Any]:
    """Build result pack for authoritative /find lock hits."""
    try:
        locked_tid = int(guess.get("locked_tmdb_id") or 0)
    except Exception:
        logger.warn_once(
            "⚠️ TMDB 锁定 ID 解析失败：已降级为未锁定处理。建议：请检查 guess 返回中的 locked_tmdb_id 字段类型。",
            key="suppressed:tmdb_lookup:locked_tid_parse",
            exc_info=True,
        )
        locked_tid = 0

    candidates: List[Dict[str, Any]] = []
    try:
        for candidate in guess.get("candidates") or []:
            if isinstance(candidate, dict) and int(candidate.get("tmdb_id") or 0) > 0:
                cand = dict(candidate)
                cand.setdefault("_locked", True)
                cand.setdefault("_lock_reason", str(guess.get("lock_reason") or "external_id_find"))
                candidates.append(cand)
    except Exception:
        logger.warn_once(
            "⚠️ TMDB 锁定候选构建失败：已降级继续（不影响主流程）。建议：请检查 candidates 列表元素结构是否包含 tmdb_id。",
            key="suppressed:tmdb_lookup:locked_candidates_build",
            exc_info=True,
        )
        candidates = []

    picked = guess.get("picked") if isinstance(guess.get("picked"), dict) else None
    if picked and int(picked.get("tmdb_id") or 0) > 0:
        picked = dict(picked)
        picked.setdefault("_locked", True)
        picked.setdefault("_lock_reason", str(guess.get("lock_reason") or "external_id_find"))
        if not any(int(item.get("tmdb_id") or 0) == int(picked.get("tmdb_id") or 0) for item in candidates):
            candidates = [picked] + candidates
    elif candidates:
        picked = dict(candidates[0])

    used_title = str((picked or {}).get("title") or guess.get("title") or "").strip()
    used_year = (picked or {}).get("year") if isinstance(picked, dict) else guess.get("year")
    used_mt = str((picked or {}).get("media_type") or guess.get("media_type") or (force_mt or "")).strip().lower()
    used_season = guess.get("season") if guess.get("season") is not None else season_hint_eff
    return build_tmdb_candidate_payload(
        cands_all=list(candidates),
        cands_show=list(candidates),
        used_title=used_title,
        used_year=used_year,
        used_mt=used_mt,
        used_season=used_season,
        selected_hints=[str(hint or "").strip()] if hint else [],
        hint_src=dict(hint_src or {}),
        has_main_hint=bool(has_main_hint),
        locked=True,
        locked_tmdb_id=locked_tid,
        lock_reason=str(guess.get("lock_reason") or "external_id_find"),
        lock_external_id=str(guess.get("lock_external_id") or ""),
        lock_provider=str(guess.get("lock_provider") or ""),
        lock_stage=str(lock_stage),
    )


def _year_guard_matches(
    *,
    strict_year: Optional[int],
    q_year: Optional[int],
    candidate_year: Any,
) -> bool:
    """Check year guard for stage-A early stop."""
    try:
        if isinstance(strict_year, int) and isinstance(candidate_year, int) and int(candidate_year) != int(strict_year):
            return False
        if isinstance(q_year, int) and isinstance(candidate_year, int) and abs(int(candidate_year) - int(q_year)) > 1:
            return False
    except Exception:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：year guard 检查失败（已忽略） - strict_year={strict_year}, q_year={q_year}, cand_year={candidate_year}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
    return True


def _collision_guard_matches(
    *,
    query_title: str,
    score: float,
    coverage: float,
    gap: float,
) -> bool:
    """Protect stage-A early stop for generic short titles."""
    try:
        query_text = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", " ", str(query_title or "")).strip().lower()
        stop_words = {
            "the",
            "a",
            "an",
            "of",
            "and",
            "to",
            "in",
            "on",
            "at",
            "for",
            "with",
            "from",
            "season",
            "s",
            "ep",
            "episode",
        }
        tokens = [token for token in query_text.split() if token and token not in stop_words]
        collision_words = {
            "young",
            "love",
            "home",
            "life",
            "story",
            "town",
            "city",
            "girl",
            "boy",
            "man",
            "woman",
            "world",
            "family",
            "time",
            "day",
            "night",
            "dream",
            "star",
            "king",
            "queen",
            "game",
        }
        if len(tokens) > 2:
            return True
        if any(token in collision_words for token in tokens):
            return bool(score >= 0.985 and coverage >= 0.70 and gap >= 0.18)
        return bool(score >= 0.975 and coverage >= 0.65 and gap >= 0.15)
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：collision guard 检查失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")
        return True


def _stage_a_stable_local(
    guess: Dict[str, Any],
    *,
    strict_year: Optional[int],
    q_year: Optional[int],
) -> bool:
    """Use stage strategy stability plus local guards."""
    try:
        candidates = guess.get("candidates") or []
        if not isinstance(candidates, list) or not candidates:
            return False
        candidates = [item for item in candidates if isinstance(item, dict)]
        if not candidates:
            return False
        candidates.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
        stability = _stage_a_stable(candidates)
        if not stability.get("is_stable", False):
            return False

        best = candidates[0]
        top_score = float(stability.get("top_score", 0.0))
        coverage = float(stability.get("top_coverage", 0.0))
        gap = float(stability.get("gap", 0.0))
        if not _year_guard_matches(strict_year=strict_year, q_year=q_year, candidate_year=best.get("year")):
            return False
        if stability.get("can_early_stop", False):
            return True
        if top_score >= 0.93 and coverage >= 0.60:
            return True
        return _collision_guard_matches(query_title=str(guess.get("title") or ""), score=top_score, coverage=coverage, gap=gap) and bool(
            top_score >= 0.88 and coverage >= 0.60 and gap >= 0.12
        )
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：stage A stable 检查失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")
        return False


async def _run_stage_a(
    *,
    primary_hint: str,
    force_mt: Optional[str],
    hint_src: Dict[str, str],
    has_main_hint: bool,
    season_hint_eff: Optional[int],
    strict_year: Optional[int],
    q_year: Optional[int],
    tmdb_matcher: Any,
) -> Tuple[Dict[str, Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Run stage-A full guess and catch lock hits."""
    gmap: Dict[str, Dict[str, Any]] = {}
    if not primary_hint:
        return gmap, None

    try:
        guess = await tmdb_matcher.guess_tmdb_from_filename(primary_hint, force_media_type=force_mt, mode="full")
    except Exception as e:
        logger.warn_once("stageA guess 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return gmap, None

    if not isinstance(guess, dict):
        return gmap, None
    gmap[primary_hint] = guess

    try:
        if bool(guess.get("locked")) and int(guess.get("locked_tmdb_id") or 0) > 0:
            return gmap, _build_locked_pack(
                hint=primary_hint,
                guess=guess,
                lock_stage="stage_a",
                hint_src=hint_src,
                has_main_hint=has_main_hint,
                force_mt=force_mt,
                season_hint_eff=season_hint_eff,
            )
    except Exception:
        logger.warn_once(
            "⚠️ Stage-A 锁定命中解析失败：已降级继续（不影响主流程）。建议：请检查 guess 返回结构（locked/locked_tmdb_id）是否为预期类型。",
            key="suppressed:tmdb_lookup:stage_a_lock_parse",
            exc_info=True,
        )
    return gmap, None


def _decide_stage_b(
    *,
    primary_hint: str,
    gmap: Dict[str, Dict[str, Any]],
    strict_year: Optional[int],
    q_year: Optional[int],
    bilingual_main: bool,
) -> tuple[bool, str]:
    """Decide whether stage-B light queries should run."""
    skip_reason = ""
    run_stage_b = True
    try:
        if primary_hint and _stage_a_stable_local(gmap.get(primary_hint) or {}, strict_year=strict_year, q_year=q_year):
            run_stage_b = False
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：stage A stable 判断失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")
        run_stage_b = True

    try:
        if primary_hint:
            guess = gmap.get(primary_hint) or {}
            candidates = guess.get("candidates") if isinstance(guess, dict) else None
            if isinstance(candidates, list) and len(candidates) == 1 and isinstance(candidates[0], dict):
                score = float(candidates[0].get("score") or 0.0)
                coverage = float(candidates[0].get("coverage") or 0.0)
                if score >= 0.99 and coverage >= 0.95:
                    run_stage_b = False
                    skip_reason = "full_high_conf_unique"
                    biz.detail("Stage-B 已跳过：full 高置信唯一候选", 原因=skip_reason, top_score=round(score, 3), top_cov=round(coverage, 3))
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：Stage-B 跳过判断失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)

    if bilingual_main and (not skip_reason):
        run_stage_b = True
    return run_stage_b, skip_reason


def _hint_query_key_extended(
    hint: str,
    tmdb_matcher: Any,
) -> tuple[str, int, int]:
    """Deduplicate stage-B hints by normalized query key."""
    text = str(hint or "").strip()
    if not text:
        return ("", 0, 0)
    base_key = _hint_query_key(text)
    try:
        title0, year0, _mt0 = tmdb_matcher.parse_title_year_from_filename(text)
    except Exception:
        logger.warn_once(
            "⚠️ Stage-B 去重：解析标题/年份失败：已降级继续（不影响主流程）。建议：可忽略；如频繁出现请检查文件名格式或解析器实现。",
            key="suppressed:tmdb_lookup:parse_title_year",
            exc_info=True,
        )
        title0, year0 = "", None
    title = base_key if base_key else (str(title0 or "").strip() or text)
    title = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", " ", title).strip().lower()
    year = int(year0) if isinstance(year0, int) else 0
    sm = re.search(r"(?i)\bS(\d{1,2})\b|\bSeason\s*(\d{1,2})\b", text)
    season = 0
    if sm:
        try:
            season = int(sm.group(1) or sm.group(2) or 0)
        except Exception:
            logger.warn_once(
                "⚠️ Stage-B 去重：解析季号失败：已按 0 处理。建议：如需识别季号请确保文件名包含 S01/Season 1 等标准格式。",
                key="suppressed:tmdb_lookup:parse_season",
                exc_info=True,
            )
            season = 0
    return (title, year, season)


def _dedupe_stage_b_hints(
    *,
    selected_hints: List[str],
    primary_hint: str,
    tmdb_matcher: Any,
) -> List[str]:
    """Keep only one strongest non-redundant stage-B hint."""
    hs_b = [hint for hint in selected_hints if hint and hint != primary_hint]
    try:
        seen = set()
        if primary_hint:
            seen.add(_hint_query_key_extended(primary_hint, tmdb_matcher))
        uniq: list[str] = []
        for hint in hs_b:
            key = _hint_query_key_extended(hint, tmdb_matcher)
            if key in seen:
                continue
            seen.add(key)
            uniq.append(hint)
        uniq.sort(key=lambda item: _title_quality_score(str(item or "")), reverse=True)
        return uniq[:1]
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：stage B dedupe 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")
        return hs_b


async def _run_stage_b(
    *,
    hs_b: List[str],
    force_mt: Optional[str],
    tmdb_matcher: Any,
) -> Dict[str, Dict[str, Any]]:
    """Run stage-B light guesses for surviving secondary hints."""
    if not hs_b:
        return {}

    sem = asyncio.Semaphore(1)

    async def _guess_one_light(hint: str) -> Tuple[str, Dict[str, Any]]:
        async with sem:
            return hint, await tmdb_matcher.guess_tmdb_from_filename(hint, force_media_type=force_mt, mode="light")

    updates: Dict[str, Dict[str, Any]] = {}
    try:
        results = await asyncio.gather(*[_guess_one_light(hint) for hint in hs_b], return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                biz.warn_once(
                    f"⚠️ 非关键异常已忽略：并行任务失败（已忽略）：{type(result).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    错误=str(result),
                )
                continue
            if isinstance(result, tuple) and len(result) == 2:
                hint, guess = result
                if isinstance(guess, dict):
                    updates[str(hint)] = guess
    except Exception as e:
        logger.warn_once("stageB concurrent guess 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
    return updates


def _locked_pack_from_gmap(
    *,
    gmap: Dict[str, Dict[str, Any]],
    hint_src: Dict[str, str],
    has_main_hint: bool,
    force_mt: Optional[str],
    season_hint_eff: Optional[int],
) -> Optional[Dict[str, Any]]:
    """Short-circuit on stage-B lock hits."""
    try:
        for hint, guess in (gmap or {}).items():
            try:
                if isinstance(guess, dict) and bool(guess.get("locked")) and int(guess.get("locked_tmdb_id") or 0) > 0:
                    return _build_locked_pack(
                        hint=str(hint or ""),
                        guess=guess,
                        lock_stage="stage_b",
                        hint_src=hint_src,
                        has_main_hint=has_main_hint,
                        force_mt=force_mt,
                        season_hint_eff=season_hint_eff,
                    )
            except Exception:
                logger.warn_once(
                    "⚠️ Stage-B 锁定候选解析失败：已跳过该候选并继续。建议：请检查候选数据结构（locked/locked_tmdb_id）是否正确。",
                    key="suppressed:tmdb_lookup:stage_b_lock_parse_item",
                    exc_info=True,
                )
    except Exception:
        logger.warn_once(
            "⚠️ Stage-B 锁定候选扫描失败：已降级继续（不影响主流程）。建议：请检查 gmap/candidates 数据结构与上游 guess 输出。",
            key="suppressed:tmdb_lookup:stage_b_lock_scan",
            exc_info=True,
        )
    return None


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
        forced_ids = {int(value.get("tmdb_id") or 0) for value in forced if isinstance(value, dict)}
        for value in vals:
            if not isinstance(value, dict) or not (bool(value.get("_locked")) or bool(value.get("locked"))):
                continue
            tid = int(value.get("tmdb_id") or 0)
            if tid and tid not in forced_ids:
                forced.append(value)
                forced_ids.add(tid)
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
            key=lambda item: float(item.get("_fused_score") if item.get("_fused_score") is not None else item.get("score") or 0),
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
    gmap, locked_pack = await _run_stage_a(
        primary_hint=hint_state["primary_hint"],
        force_mt=force_mt,
        hint_src=hint_state["hint_src"],
        has_main_hint=hint_state["has_main_hint"],
        season_hint_eff=season_hint_eff,
        strict_year=hint_state["strict_year"],
        q_year=q_year,
        tmdb_matcher=tmdb_matcher,
    )
    if locked_pack:
        return locked_pack

    run_stage_b, skip_stage_b_reason = _decide_stage_b(
        primary_hint=hint_state["primary_hint"],
        gmap=gmap,
        strict_year=hint_state["strict_year"],
        q_year=q_year,
        bilingual_main=hint_state["bilingual_main"],
    )
    if run_stage_b:
        gmap.update(
            await _run_stage_b(
                hs_b=_dedupe_stage_b_hints(
                    selected_hints=hint_state["selected_hints"],
                    primary_hint=hint_state["primary_hint"],
                    tmdb_matcher=tmdb_matcher,
                ),
                force_mt=force_mt,
                tmdb_matcher=tmdb_matcher,
            )
        )

    locked_pack = _locked_pack_from_gmap(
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
