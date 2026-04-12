"""Stage-A owner for staged TMDB lookup."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger_adapter

from .flow_types import build_tmdb_candidate_payload
from .stage_strategy import check_stage_a_stability as _stage_a_stable

biz = get_biz_logger_adapter(__name__)
logger = get_biz_logger_adapter(__name__)


def build_locked_pack(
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


async def run_stage_a(
    *,
    primary_hint: str,
    force_mt: Optional[str],
    hint_src: Dict[str, str],
    has_main_hint: bool,
    season_hint_eff: Optional[int],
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
            return gmap, build_locked_pack(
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


def decide_stage_b(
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


__all__ = ["build_locked_pack", "decide_stage_b", "run_stage_a"]
