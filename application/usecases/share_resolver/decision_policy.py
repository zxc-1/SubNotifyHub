from __future__ import annotations

import re
from dataclasses import dataclass

from core.logging import get_biz_logger_adapter
from core.suppress import safe_float, safe_int

from .constants import (
    DECIDE_FASTPASS_BATCH_MIN_COVERAGE,
    DECIDE_FASTPASS_BATCH_MIN_EPISODE_COVERAGE,
    DECIDE_FASTPASS_BATCH_MIN_EPISODE_SCORE,
    DECIDE_FASTPASS_BATCH_MIN_EPISODES,
    DECIDE_FASTPASS_BATCH_MIN_GAP,
    DECIDE_FASTPASS_BATCH_MIN_SCORE,
    DECIDE_FASTPASS_BATCH_MIN_STANDARD_RATE,
    DECIDE_FASTPASS_STRICT_MIN_COVERAGE,
    DECIDE_FASTPASS_STRICT_MIN_EPISODE_SCORE,
    DECIDE_FASTPASS_STRICT_MIN_GAP,
    DECIDE_FASTPASS_STRICT_MIN_SCORE,
    DECIDE_MIN_EVIDENCE_LEVEL,
    DECIDE_RESCORE_MAX_GAP,
    DECIDE_RESCORE_MIN_COVERAGE,
    DECIDE_RESCORE_MIN_SCORE,
    DECIDE_SINGLE_UPGRADE_COLLISION_MIN_COVERAGE,
    DECIDE_SINGLE_UPGRADE_COLLISION_MIN_SCORE,
    DECIDE_SINGLE_UPGRADE_GAP,
    DECIDE_SINGLE_UPGRADE_MAX_YEAR_DIFF,
    DECIDE_SINGLE_UPGRADE_MIN_COVERAGE,
    DECIDE_SINGLE_UPGRADE_MIN_SCORE,
    DECIDE_STRONG_EQ_MAX_YEAR_DIFF,
    DECIDE_STRONG_EQ_MIN_COVERAGE,
    DECIDE_STRONG_EQ_MIN_SCORE,
    DECIDE_WEAK_SINGLE_AUTO_SUBSCRIBE_MIN_SCORE,
)
from .decision_ports import _tmdb_matcher, tmdb_detail_safe
from .pre_resolve_support import CandidateShim

logger = get_biz_logger_adapter(__name__)

_YEAR_IN_TITLE_RE = re.compile(r"\((19\d{2}|20\d{2})\)")
_COLLISION_TOKENS = {
    "man",
    "one",
    "family",
    "home",
    "love",
    "world",
    "life",
    "day",
    "night",
    "story",
    "journey",
    "the",
    "a",
    "an",
    "and",
    "男人",
    "一个",
    "家庭",
    "家",
    "爱情",
    "世界",
    "人生",
    "故事",
    "旅程",
}


@dataclass
class SingleCandidateUpgradeResult:
    upgraded: bool
    auto_score: float
    auto_cov: float
    auto_gap: float
    detail_fetched: bool = False


def _infer_year_from_title(t):
    try:
        m = _YEAR_IN_TITLE_RE.search(str(t or ""))
        return int(m.group(1)) if m else None
    except (ValueError, TypeError, AttributeError) as e:
        logger.detail(f"标题年份推断失败（返回 None） - title={t}, 原因={type(e).__name__}")
        return None


def _get_coverage(d):
    try:
        return float(d.get("coverage") or 0.0)
    except (ValueError, TypeError) as e:
        logger.detail(f"覆盖率解析失败（返回 0.0） - value={d.get('coverage') if isinstance(d, dict) else None}, 原因={type(e).__name__}")
        return 0.0


def _score_eff(d):
    try:
        return float(d.get("_fused_score") if d.get("_fused_score") is not None else (d.get("score") or 0.0))
    except (TypeError, ValueError):
        return 0.0


def _is_collision_risky(q_eff):
    tc = len(re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]+", q_eff))
    toks = [t.lower() for t in re.findall(r"[A-Za-z]{2,}|[\u4e00-\u9fff]+", q_eff)]
    collision_risky = bool(toks and len(toks) <= 3 and any(t in _COLLISION_TOKENS for t in toks))
    return collision_risky, tc


def _episode_aware_fastpass(
    cands_all,
    used_season,
    ev_level,
    count_mismatch,
    standard_rate,
    episode_set,
    episode_best_files,
):
    if not cands_all or used_season is None or ev_level < DECIDE_MIN_EVIDENCE_LEVEL or count_mismatch:
        return False

    try:
        top0 = cands_all[0]
        top1 = cands_all[1] if len(cands_all) > 1 else None

        sim = float(top0.get("score") or 0.0)
        cov0 = _get_coverage(top0)
        ep_sc = float(top0.get("_episode_score") or 0.0)

        bsf = float(top0.get("_fused_score") if top0.get("_fused_score") is not None else (top0.get("score") or 0.0))
        ssf = 0.0
        if isinstance(top1, dict):
            ssf = float(top1.get("_fused_score") if top1.get("_fused_score") is not None else (top1.get("score") or 0.0))
        gap = bsf - ssf

        mt0 = str(top0.get("media_type") or "").strip().lower()
        if mt0 != "tv":
            return False

        if (
            sim >= DECIDE_FASTPASS_STRICT_MIN_SCORE
            and ep_sc >= DECIDE_FASTPASS_STRICT_MIN_EPISODE_SCORE
            and gap >= DECIDE_FASTPASS_STRICT_MIN_GAP
            and cov0 >= DECIDE_FASTPASS_STRICT_MIN_COVERAGE
        ):
            return True

        try:
            sr = float(standard_rate or 0.0)
        except (TypeError, ValueError):
            sr = 0.0
        try:
            total_eps = int(len(episode_set or []))
        except (TypeError, ValueError):
            total_eps = 0
        try:
            best_eps = int(len(episode_best_files or []))
        except (TypeError, ValueError):
            best_eps = 0

        cov_eps = (float(best_eps) / float(total_eps)) if total_eps > 0 else 0.0
        if (
            sr >= DECIDE_FASTPASS_BATCH_MIN_STANDARD_RATE
            and total_eps >= DECIDE_FASTPASS_BATCH_MIN_EPISODES
            and cov_eps >= DECIDE_FASTPASS_BATCH_MIN_EPISODE_COVERAGE
            and sim >= DECIDE_FASTPASS_BATCH_MIN_SCORE
            and ep_sc >= DECIDE_FASTPASS_BATCH_MIN_EPISODE_SCORE
            and gap >= DECIDE_FASTPASS_BATCH_MIN_GAP
            and cov0 >= DECIDE_FASTPASS_BATCH_MIN_COVERAGE
        ):
            return True

        return False
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：分集快速通道判断失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
        return False


def _mk_scored_candidates(cs):
    out = []
    for d in cs:
        try:
            tid0 = int(d.get("tmdb_id") or 0)
        except (ValueError, TypeError) as e:
            logger.detail(f"TMDB ID 解析失败（跳过候选） - value={d.get('tmdb_id') if isinstance(d, dict) else None}, 原因={type(e).__name__}")
            continue
        if tid0 <= 0:
            continue

        mt0 = str(d.get("media_type") or "").strip().lower() or "movie"
        title0 = str(d.get("title") or "").strip() or str(d.get("name") or "").strip()
        y0 = d.get("year")
        try:
            y0 = int(y0) if y0 not in (None, "") else None
        except (ValueError, TypeError) as e:
            logger.detail(f"年份解析失败（视为无年份） - value={y0}, 原因={type(e).__name__}")
            y0 = None
        try:
            rating0 = float(d.get("rating") or 0.0)
        except (ValueError, TypeError) as e:
            logger.detail(f"评分解析失败（使用 0.0） - value={d.get('rating') if isinstance(d, dict) else None}, 原因={type(e).__name__}")
            rating0 = 0.0
        try:
            vc0 = int(d.get("vote_count") or 0)
        except (ValueError, TypeError) as e:
            logger.detail(f"投票数解析失败（使用 0） - value={d.get('vote_count') if isinstance(d, dict) else None}, 原因={type(e).__name__}")
            vc0 = 0

        extra0 = dict(d)
        extra0["_match"] = {"coverage": _get_coverage(d)}
        out.append(
            (
                CandidateShim(
                    tmdb_id=tid0,
                    media_type=mt0,
                    title=title0,
                    year=y0,
                    rating=rating0,
                    vote_count=vc0,
                    score=1.0,
                    extra=extra0,
                ),
                _score_eff(d),
            )
        )
    return out


async def _maybe_fill_top_year_and_repick(
    *,
    ok_pick,
    q_year,
    cands_all,
    ctx,
    tmdb_matcher_factory=None,
    tmdb_detail_fetcher=None,
):
    tmdb_matcher_factory = tmdb_matcher_factory or _tmdb_matcher
    tmdb_detail_fetcher = tmdb_detail_fetcher or tmdb_detail_safe

    if (not ok_pick) or q_year is None or (not cands_all):
        return ok_pick

    try:
        top0 = cands_all[0]
        top0_y = safe_int(top0.get("year")) or _infer_year_from_title(str(top0.get("title") or ""))
        if top0_y is not None:
            return ok_pick

        tid0 = int(top0.get("tmdb_id") or 0)
        mt0 = str(top0.get("media_type") or "").strip().lower() or None
        if tid0 <= 0:
            return ok_pick

        det = await tmdb_detail_fetcher(tid0, prefer_media_type=mt0, timeout=3.0)
        if not (isinstance(det, dict) and det):
            return ok_pick

        if det.get("year") not in (None, ""):
            top0["year"] = det.get("year")
        if det.get("title"):
            top0["title"] = str(det.get("title")).strip()
        return tmdb_matcher_factory().should_auto_pick(_mk_scored_candidates(cands_all), ctx=ctx)
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：Top1 详情补年份失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
        return ok_pick


async def _maybe_rescore_top_candidates(
    *,
    cands_all,
    q_title,
    q_year,
    ctx,
    ok_pick,
    tmdb_matcher_factory=None,
    tmdb_detail_fetcher=None,
):
    tmdb_matcher_factory = tmdb_matcher_factory or _tmdb_matcher
    tmdb_detail_fetcher = tmdb_detail_fetcher or tmdb_detail_safe

    if (not q_title) or len(cands_all) < 2:
        return cands_all, ok_pick

    try:
        bs = float(cands_all[0].get("score") or 0.0)
        ss = float(cands_all[1].get("score") or 0.0)
        gap = bs - ss
        should_rescore = bs >= DECIDE_RESCORE_MIN_SCORE and gap < DECIDE_RESCORE_MAX_GAP and _get_coverage(cands_all[0]) >= DECIDE_RESCORE_MIN_COVERAGE
        if not should_rescore:
            return cands_all, ok_pick

        for i in (0, 1, 2):
            if i >= len(cands_all):
                continue
            d0 = cands_all[i]
            tid0 = int(d0.get("tmdb_id") or 0)
            mt0 = str(d0.get("media_type") or "").strip().lower() or None
            if tid0 <= 0:
                continue
            det = await tmdb_detail_fetcher(tid0, prefer_media_type=mt0, timeout=3.0)
            if not det:
                continue
            cand0 = CandidateShim(
                tmdb_id=tid0,
                media_type=str(det.get("media_type") or (mt0 or "movie")),
                title=str(det.get("title") or "").strip(),
                year=det.get("year"),
                rating=safe_float(det.get("rating"), default=0.0) or 0.0,
                vote_count=safe_int(det.get("vote_count"), default=0) or 0,
                score=1.0,
                extra=det,
            )
            ns, nc, _ = tmdb_matcher_factory().score_candidate_meta(q_title, q_year, cand0)
            rescored = round(max(float(d0.get("score") or 0.0), float(ns)), 3)
            d0["score"] = rescored
            d0["_fused_score"] = rescored
            d0["coverage"] = round(max(float(d0.get("coverage") or 0.0), float(nc)), 3)
            d0["_details_checked"] = True

        cands_all = sorted(cands_all, key=_score_eff, reverse=True)
        return cands_all, tmdb_matcher_factory().should_auto_pick(_mk_scored_candidates(cands_all), ctx=ctx)
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：详情重评分失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
        return cands_all, ok_pick


def _single_candidate_query_text(q_title, used_title):
    return str((q_title or used_title or "")).strip()


def _picked_candidate_identity(picked):
    tid0 = int(picked.get("tmdb_id") or 0)
    mt0 = str(picked.get("media_type") or "").strip().lower() or None
    return (tid0, mt0) if tid0 > 0 else None


def _single_candidate_from_detail(det, tid0, mt0):
    return CandidateShim(
        tmdb_id=tid0,
        media_type=str(det.get("media_type") or (mt0 or "movie")),
        title=str(det.get("title") or "").strip(),
        year=det.get("year"),
        rating=safe_float(det.get("rating"), default=0.0) or 0.0,
        vote_count=safe_int(det.get("vote_count"), default=0) or 0,
        score=1.0,
        extra=det,
    )


def _update_single_candidate_scores(*, result, picked, cands_all, current_score, current_cov, new_score, new_coverage):
    result.auto_score = float(max(float(current_score), float(new_score)))
    result.auto_cov = float(max(float(current_cov), float(new_coverage)))
    picked["score"] = round(result.auto_score, 3)
    picked["coverage"] = round(result.auto_cov, 3)
    try:
        cands_all[0]["score"] = picked["score"]
        cands_all[0]["coverage"] = picked["coverage"]
        cands_all[0]["_details_checked"] = True
    except (KeyError, IndexError, TypeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：候选列表更新失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


def _single_candidate_year_conflicts(det, q_year):
    det_y = safe_int(det.get("year"))
    return q_year is not None and det_y is not None and abs(int(det_y) - int(q_year)) >= DECIDE_SINGLE_UPGRADE_MAX_YEAR_DIFF


def _single_candidate_thresholds(token_count, collision_risky):
    if token_count <= 1 or collision_risky:
        return DECIDE_SINGLE_UPGRADE_COLLISION_MIN_SCORE, DECIDE_SINGLE_UPGRADE_COLLISION_MIN_COVERAGE
    return DECIDE_SINGLE_UPGRADE_MIN_SCORE, DECIDE_SINGLE_UPGRADE_MIN_COVERAGE


def _single_candidate_media_type_blocked(force_mt, picked):
    return force_mt == "tv" and str(picked.get("media_type") or "").strip().lower() == "movie"


def _mark_single_candidate_upgrade(*, result, picked, cands_all, current_gap):
    result.upgraded = True
    result.auto_gap = max(float(current_gap or 0.0), DECIDE_SINGLE_UPGRADE_GAP)
    picked["gap"] = result.auto_gap
    try:
        cands_all[0]["gap"] = result.auto_gap
        cands_all[0]["_single_candidate_auto_strong"] = True
    except (KeyError, IndexError, TypeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：候选列表更新失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


async def _single_candidate_auto_upgrade(
    *,
    picked,
    cands_all,
    q_title,
    used_title,
    q_year,
    force_mt,
    has_main_hint,
    current_score,
    current_cov,
    current_gap,
    tmdb_matcher_factory=None,
    tmdb_detail_fetcher=None,
):
    tmdb_matcher_factory = tmdb_matcher_factory or _tmdb_matcher
    tmdb_detail_fetcher = tmdb_detail_fetcher or tmdb_detail_safe

    result = SingleCandidateUpgradeResult(
        upgraded=False,
        auto_score=current_score,
        auto_cov=current_cov,
        auto_gap=current_gap,
    )

    if len(cands_all) != 1 or not has_main_hint:
        return result

    q_eff = _single_candidate_query_text(q_title, used_title)
    if not q_eff:
        return result

    try:
        collision_risky, tc = _is_collision_risky(q_eff)

        identity = _picked_candidate_identity(picked)
        if identity is None:
            return result
        tid0, mt0 = identity

        det = await tmdb_detail_fetcher(tid0, prefer_media_type=mt0, timeout=3.0)
        if not isinstance(det, dict) or not det:
            return result

        result.detail_fetched = True

        cand0 = _single_candidate_from_detail(det, tid0, mt0)
        ns, nc, _ = tmdb_matcher_factory().score_candidate_meta(q_eff, q_year, cand0)
        _update_single_candidate_scores(
            result=result,
            picked=picked,
            cands_all=cands_all,
            current_score=current_score,
            current_cov=current_cov,
            new_score=ns,
            new_coverage=nc,
        )

        if _single_candidate_year_conflicts(det, q_year):
            return result

        th_s, th_c = _single_candidate_thresholds(tc, collision_risky)

        if _single_candidate_media_type_blocked(force_mt, picked):
            return result

        if result.auto_score >= th_s and result.auto_cov >= th_c:
            _mark_single_candidate_upgrade(result=result, picked=picked, cands_all=cands_all, current_gap=current_gap)

        return result
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：单候选自动升级失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
        return result


def _maybe_apply_strong_eq(
    *,
    cands_all,
    ev_level,
    ui_n,
    q_year,
    used_year,
    used_mt,
    force_mt,
    used_season,
):
    try:
        if ev_level < 2 or ui_n != 1 or not cands_all:
            return False

        top0 = cands_all[0] if isinstance(cands_all[0], dict) else None
        if not isinstance(top0, dict):
            return False

        if _score_eff(top0) < DECIDE_STRONG_EQ_MIN_SCORE or _get_coverage(top0) < DECIDE_STRONG_EQ_MIN_COVERAGE:
            return False

        mt0 = str(top0.get("media_type") or used_mt or "").strip().lower()
        if (str(force_mt or used_mt or "").strip().lower() != "movie") or (mt0 != "movie") or (used_season is not None):
            return False

        y_need = q_year if isinstance(q_year, int) else (used_year if isinstance(used_year, int) else None)
        y_cand = safe_int(top0.get("year")) or _infer_year_from_title(str(top0.get("title") or ""))
        if y_need is None or y_cand is None:
            return False

        return abs(int(y_need) - int(y_cand)) <= int(DECIDE_STRONG_EQ_MAX_YEAR_DIFF)
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：强证据等价条件判断失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
        return False


def _maybe_enable_weak_single_auto_subscribe(
    *,
    ok_pick,
    ui_n,
    cands_all,
    ev_level,
):
    if ok_pick or ui_n != 1 or not cands_all or ev_level < 1:
        return False

    try:
        top0 = cands_all[0] if isinstance(cands_all[0], dict) else None
        return bool(isinstance(top0, dict) and int(top0.get("tmdb_id") or 0) > 0 and _score_eff(top0) >= float(DECIDE_WEAK_SINGLE_AUTO_SUBSCRIBE_MIN_SCORE))
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：单候选弱自动订阅判断失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
        return False


__all__ = [
    "SingleCandidateUpgradeResult",
    "_COLLISION_TOKENS",
    "_episode_aware_fastpass",
    "_get_coverage",
    "_infer_year_from_title",
    "_is_collision_risky",
    "_maybe_apply_strong_eq",
    "_maybe_enable_weak_single_auto_subscribe",
    "_maybe_fill_top_year_and_repick",
    "_maybe_rescore_top_candidates",
    "_mk_scored_candidates",
    "_score_eff",
    "_single_candidate_auto_upgrade",
]
