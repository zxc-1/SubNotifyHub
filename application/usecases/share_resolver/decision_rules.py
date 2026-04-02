from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import import_module

from core.logging import get_biz_logger_adapter
from core.suppress import safe_int

from .constants import (
    DECIDE_EVIDENCE_GATE_LEVEL,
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
    DECIDE_STRENGTH_MANY_CANDIDATES,
    DECIDE_STRENGTH_MANY_CANDIDATES_MIN_GAP,
    DECIDE_STRENGTH_MAX_YEAR_DIFF,
    DECIDE_STRENGTH_SHORT_TITLE_MAX_LEN,
    DECIDE_STRONG_EQ_MAX_YEAR_DIFF,
    DECIDE_STRONG_EQ_MIN_COVERAGE,
    DECIDE_STRONG_EQ_MIN_SCORE,
    DECIDE_WEAK_SINGLE_AUTO_SUBSCRIBE_MIN_SCORE,
)
from .flow_types import build_candidate_decision_payload
from .gateways import tmdb_detail_safe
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


def _ports_access_module():
    return import_module("application.usecases.share_resolver.ports_access")


def _tmdb_matcher():
    return _ports_access_module().tmdb()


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
        extra0["_match"] = {"coverage": float(d.get("coverage") or 0.0)}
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
):
    """补全 top1 年份后，再重新跑一次自动挑选。"""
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

        det = await tmdb_detail_safe(tid0, prefer_media_type=mt0, timeout=3.0)
        if not (isinstance(det, dict) and det):
            return ok_pick

        if det.get("year") not in (None, ""):
            top0["year"] = det.get("year")
        if det.get("title"):
            top0["title"] = str(det.get("title")).strip()
        return _tmdb_matcher().should_auto_pick(_mk_scored_candidates(cands_all), ctx=ctx)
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
):
    """拉详情重评分后，重新排序并再跑一次自动挑选。"""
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
            det = await tmdb_detail_safe(tid0, prefer_media_type=mt0, timeout=3.0)
            if not det:
                continue
            cand0 = CandidateShim(
                tmdb_id=tid0,
                media_type=str(det.get("media_type") or (mt0 or "movie")),
                title=str(det.get("title") or "").strip(),
                year=det.get("year"),
                rating=float(det.get("rating") or 0.0),
                vote_count=int(det.get("vote_count") or 0),
                score=1.0,
                extra=det,
            )
            ns, nc, _ = _tmdb_matcher().score_candidate_meta(q_title, q_year, cand0)
            d0["score"] = round(max(float(d0.get("score") or 0.0), float(ns)), 3)
            d0["coverage"] = round(max(float(d0.get("coverage") or 0.0), float(nc)), 3)
            d0["_details_checked"] = True

        cands_all = sorted(cands_all, key=_score_eff, reverse=True)
        return cands_all, _tmdb_matcher().should_auto_pick(_mk_scored_candidates(cands_all), ctx=ctx)
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：详情重评分失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
        return cands_all, ok_pick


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
):
    result = SingleCandidateUpgradeResult(
        upgraded=False,
        auto_score=current_score,
        auto_cov=current_cov,
        auto_gap=current_gap,
    )

    if len(cands_all) != 1 or not has_main_hint:
        return result

    q_eff = str((q_title or used_title or "")).strip()
    if not q_eff:
        return result

    try:
        collision_risky, tc = _is_collision_risky(q_eff)

        tid0 = int(picked.get("tmdb_id") or 0)
        mt0 = str(picked.get("media_type") or "").strip().lower() or None
        if tid0 <= 0:
            return result

        det = await tmdb_detail_safe(tid0, prefer_media_type=mt0, timeout=3.0)
        if not isinstance(det, dict) or not det:
            return result

        result.detail_fetched = True

        cand0 = CandidateShim(
            tmdb_id=tid0,
            media_type=str(det.get("media_type") or (mt0 or "movie")),
            title=str(det.get("title") or "").strip(),
            year=det.get("year"),
            rating=float(det.get("rating") or 0.0),
            vote_count=int(det.get("vote_count") or 0),
            score=1.0,
            extra=det,
        )

        ns, nc, _ = _tmdb_matcher().score_candidate_meta(q_eff, q_year, cand0)
        result.auto_score = float(max(float(current_score), float(ns)))
        result.auto_cov = float(max(float(current_cov), float(nc)))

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

        det_y = safe_int(det.get("year"))
        if q_year is not None and det_y is not None and abs(int(det_y) - int(q_year)) >= DECIDE_SINGLE_UPGRADE_MAX_YEAR_DIFF:
            return result

        th_s, th_c = DECIDE_SINGLE_UPGRADE_MIN_SCORE, DECIDE_SINGLE_UPGRADE_MIN_COVERAGE
        if tc <= 1 or collision_risky:
            th_s, th_c = DECIDE_SINGLE_UPGRADE_COLLISION_MIN_SCORE, DECIDE_SINGLE_UPGRADE_COLLISION_MIN_COVERAGE

        if force_mt == "tv" and str(picked.get("media_type") or "").strip().lower() == "movie":
            return result

        if result.auto_score >= th_s and result.auto_cov >= th_c:
            result.upgraded = True
            result.auto_gap = max(float(current_gap or 0.0), DECIDE_SINGLE_UPGRADE_GAP)
            picked["gap"] = result.auto_gap
            try:
                cands_all[0]["gap"] = result.auto_gap
                cands_all[0]["_single_candidate_auto_strong"] = True
            except (KeyError, IndexError, TypeError) as e:
                logger.warn_once(
                    f"⚠️ 非关键异常已忽略：候选列表更新失败（已忽略） - 原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )

        return result
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：单候选自动升级失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
        return result


def _empty_decision_result(cands_all):
    return {
        "ok_pick": False,
        "picked": None,
        "auto_strength": "weak",
        "cands_all": cands_all,
        "auto_score": 0.0,
        "auto_cov": 0.0,
        "auto_gap": 0.0,
    }


def _build_auto_pick_context(
    *,
    q_title,
    used_title,
    q_year,
    force_mt,
    selected_hints_count,
    has_main_hint,
    standard_rate,
    episode_set,
    episode_best_files,
    episode_dup_count,
    count_mismatch,
):
    return {
        "selected_hints_count": int(selected_hints_count or 0),
        "has_main_hint": bool(has_main_hint),
        "require_consensus": bool((selected_hints_count or 0) >= 2),
        "force_media_type": force_mt,
        "query_title": (q_title or used_title or "").strip(),
        "query_year": q_year,
        "standard_rate": float(standard_rate or 0.0),
        "episode_count": int(len(episode_set or []) if episode_set is not None else 0),
        "episode_best_count": int(len(episode_best_files or []) if episode_best_files is not None else 0),
        "episode_dup_count": int(episode_dup_count or 0),
        "count_mismatch": bool(count_mismatch),
    }


def _ui_candidate_count(cands_show_count, cands_all):
    try:
        return int(cands_show_count) if cands_show_count is not None else int(len(cands_all or []))
    except (TypeError, ValueError):
        return int(len(cands_all or []))


def _pick_auto_candidate(
    *,
    ok_pick,
    cands_all,
):
    if (not ok_pick) or (not cands_all):
        return None

    best_c = cands_all[0]
    return {k: best_c.get(k) for k in ("tmdb_id", "title", "year", "media_type", "score", "coverage", "rating", "vote_count", "gap")}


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


def _compute_auto_metrics(
    *,
    picked,
    cands_all,
):
    auto_score = float(picked.get("score") or 0.0)
    auto_cov = float(picked.get("coverage") or 0.0) if picked.get("coverage") is not None else 0.0
    auto_gap = float(picked.get("gap") or 0.0)
    auto_year = safe_int(picked.get("year")) or _infer_year_from_title(str(picked.get("title") or ""))

    if auto_gap <= 0.0 and len(cands_all) > 1:
        auto_gap = float(cands_all[0].get("score") or 0.0) - float(cands_all[1].get("score") or 0.0)

    return auto_score, auto_cov, auto_gap, auto_year


def _apply_auto_strength_rules(
    *,
    ok_pick,
    strong_eq,
    weak_single_auto_sub,
    cands_all,
    q_title,
    used_title,
    q_year,
    auto_year,
    force_mt,
    picked,
    auto_gap,
):
    auto_strength = "strong" if ok_pick else "weak"
    if not ok_pick:
        return auto_strength

    if strong_eq:
        auto_strength = "medium"
    if weak_single_auto_sub:
        auto_strength = "weak"
    if strong_eq:
        return auto_strength

    if len(cands_all) <= 1:
        auto_strength = "weak"
    if q_year is not None and auto_year is None:
        auto_strength = "weak"
    if q_year is not None and auto_year is not None and abs(int(auto_year) - int(q_year)) >= DECIDE_STRENGTH_MAX_YEAR_DIFF:
        auto_strength = "weak"
    if force_mt == "tv" and str(picked.get("media_type") or "").strip().lower() == "movie":
        auto_strength = "weak"
    if len(cands_all) >= DECIDE_STRENGTH_MANY_CANDIDATES and auto_gap < DECIDE_STRENGTH_MANY_CANDIDATES_MIN_GAP:
        auto_strength = "weak"

    q_eff = str((q_title or used_title or "")).strip()
    if len(q_eff) <= DECIDE_STRENGTH_SHORT_TITLE_MAX_LEN:
        auto_strength = "weak"
    return auto_strength


def _apply_evidence_gate(
    *,
    ok_pick,
    picked,
    auto_strength,
    auto_score,
    auto_cov,
    auto_gap,
    evidence_level,
    strong_eq,
    cands_all,
):
    if evidence_level > DECIDE_EVIDENCE_GATE_LEVEL or strong_eq:
        return ok_pick, picked, auto_strength, auto_score, auto_cov, auto_gap, False

    gated = True
    keep_single = bool(ok_pick and isinstance(picked, dict) and len(cands_all) == 1)
    if not keep_single:
        ok_pick = False
        picked = None
        auto_score = 0.0
        auto_cov = 0.0
        auto_gap = 0.0
    return ok_pick, picked, "weak", auto_score, auto_cov, auto_gap, gated


def _resolve_decision_name(
    *,
    ok_pick,
    picked,
    auto_strength,
    ui_n,
):
    try:
        if bool(ok_pick) and isinstance(picked, dict) and int(picked.get("tmdb_id") or 0) > 0:
            if auto_strength in {"strong", "medium"}:
                return "auto_bind"
            if auto_strength == "weak" and ui_n == 1:
                return "auto_subscribe_weak_single"
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：decision 枚举生成失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
    return "need_manual_pick"


def _build_decision_result(
    *,
    ok_pick,
    picked,
    auto_strength,
    decision,
    decision_code,
    cands_all,
    auto_score,
    auto_cov,
    auto_gap,
    gated,
    evidence_level,
    evidence_level_desc,
):
    return {
        "ok_pick": bool(ok_pick),
        "picked": picked,
        "auto_strength": str(auto_strength or "weak"),
        "decision": str(decision),
        "decision_code": str(decision_code or ""),
        "cands_all": cands_all,
        "auto_score": float(auto_score),
        "auto_cov": float(auto_cov),
        "auto_gap": float(auto_gap),
        "gated": bool(gated),
        "evidence_level": int(evidence_level),
        "evidence_level_desc": str(evidence_level_desc or ""),
    }


def _run_initial_decision_rules(
    *,
    cands_all,
    q_title,
    q_year,
    used_title,
    used_year,
    used_mt,
    used_season,
    force_mt,
    has_main_hint,
    selected_hints_count,
    cands_show_count,
    evidence_level,
    standard_rate,
    episode_set,
    episode_best_files,
    episode_dup_count,
    count_mismatch,
):
    try:
        ev_level = int(evidence_level)
    except (ValueError, TypeError) as exc:
        logger.detail(f"证据等级解析失败（使用默认值 2） - value={evidence_level}, 原因={type(exc).__name__}")
        ev_level = 2

    force_mt = str(force_mt or "").strip().lower() or None
    ctx = _build_auto_pick_context(
        q_title=q_title,
        used_title=used_title,
        q_year=q_year,
        force_mt=force_mt,
        selected_hints_count=selected_hints_count,
        has_main_hint=has_main_hint,
        standard_rate=standard_rate,
        episode_set=episode_set,
        episode_best_files=episode_best_files,
        episode_dup_count=episode_dup_count,
        count_mismatch=count_mismatch,
    )
    ui_n = _ui_candidate_count(cands_show_count, cands_all)
    ok_pick = _tmdb_matcher().should_auto_pick(_mk_scored_candidates(cands_all), ctx=ctx)
    if not ok_pick:
        ok_pick = _episode_aware_fastpass(
            cands_all=cands_all,
            used_season=used_season,
            ev_level=ev_level,
            count_mismatch=count_mismatch,
            standard_rate=standard_rate,
            episode_set=episode_set,
            episode_best_files=episode_best_files,
        )

    strong_eq = _maybe_apply_strong_eq(
        cands_all=cands_all,
        ev_level=ev_level,
        ui_n=ui_n,
        q_year=q_year,
        used_year=used_year,
        used_mt=used_mt,
        force_mt=force_mt,
        used_season=used_season,
    )
    decision_code = "AUTO_BIND_STRONG_EQ" if strong_eq else ""
    if strong_eq:
        ok_pick = True

    weak_single_auto_sub = _maybe_enable_weak_single_auto_subscribe(
        ok_pick=ok_pick,
        ui_n=ui_n,
        cands_all=cands_all,
        ev_level=ev_level,
    )
    if weak_single_auto_sub:
        ok_pick = True
        decision_code = decision_code or "AUTO_SUBSCRIBE_WEAK_SINGLE"

    return ev_level, force_mt, ctx, ui_n, ok_pick, decision_code, strong_eq, weak_single_auto_sub


def run_initial_decision_rules(**kwargs):
    return _run_initial_decision_rules(**kwargs)


async def decide_best_candidate(**kwargs):
    cands_all = kwargs["cands_all"]
    q_title = kwargs["q_title"]
    q_year = kwargs["q_year"]
    used_title = kwargs["used_title"]
    used_year = kwargs["used_year"]
    used_mt = kwargs["used_mt"]
    used_season = kwargs["used_season"]
    force_mt = kwargs["force_mt"]
    has_main_hint = kwargs["has_main_hint"]
    selected_hints_count = kwargs["selected_hints_count"]
    cands_show_count = kwargs.get("cands_show_count")
    evidence_level = kwargs.get("evidence_level", 2)
    evidence_level_desc = kwargs.get("evidence_level_desc")
    standard_rate = kwargs.get("standard_rate", 0.0)
    episode_set = kwargs.get("episode_set")
    episode_best_files = kwargs.get("episode_best_files")
    episode_dup_count = kwargs.get("episode_dup_count", 0)
    count_mismatch = kwargs.get("count_mismatch", False)

    if not isinstance(cands_all, list) or not cands_all:
        payload = _empty_decision_result(cands_all)
    else:
        ev_level, force_mt, ctx, ui_n, ok_pick, decision_code, strong_eq, weak_single_auto_sub = _run_initial_decision_rules(
            cands_all=cands_all,
            q_title=q_title,
            q_year=q_year,
            used_title=used_title,
            used_year=used_year,
            used_mt=used_mt,
            used_season=used_season,
            force_mt=force_mt,
            has_main_hint=has_main_hint,
            selected_hints_count=selected_hints_count,
            cands_show_count=cands_show_count,
            evidence_level=evidence_level,
            standard_rate=standard_rate,
            episode_set=episode_set,
            episode_best_files=episode_best_files,
            episode_dup_count=episode_dup_count,
            count_mismatch=count_mismatch,
        )
        ok_pick = await _maybe_fill_top_year_and_repick(
            ok_pick=ok_pick,
            q_year=q_year,
            cands_all=cands_all,
            ctx=ctx,
        )
        cands_all, ok_pick = await _maybe_rescore_top_candidates(
            cands_all=cands_all,
            q_title=q_title,
            q_year=q_year,
            ctx=ctx,
            ok_pick=ok_pick,
        )
        picked = _pick_auto_candidate(ok_pick=ok_pick, cands_all=cands_all)
        if not picked or not picked.get("tmdb_id"):
            payload = _empty_decision_result(cands_all)
        else:
            auto_score, auto_cov, auto_gap, auto_year = _compute_auto_metrics(
                picked=picked,
                cands_all=cands_all,
            )
            auto_strength = _apply_auto_strength_rules(
                ok_pick=ok_pick,
                strong_eq=strong_eq,
                weak_single_auto_sub=weak_single_auto_sub,
                cands_all=cands_all,
                q_title=q_title,
                used_title=used_title,
                q_year=q_year,
                auto_year=auto_year,
                force_mt=force_mt,
                picked=picked,
                auto_gap=auto_gap,
            )
            if auto_strength == "weak" and len(cands_all) == 1 and has_main_hint:
                upgrade_result = await _single_candidate_auto_upgrade(
                    picked=picked,
                    cands_all=cands_all,
                    q_title=q_title,
                    used_title=used_title,
                    q_year=q_year,
                    force_mt=force_mt,
                    has_main_hint=has_main_hint,
                    current_score=auto_score,
                    current_cov=auto_cov,
                    current_gap=auto_gap,
                )
                auto_score = upgrade_result.auto_score
                auto_cov = upgrade_result.auto_cov
                auto_gap = upgrade_result.auto_gap
                if upgrade_result.upgraded:
                    auto_strength = "strong"
            ok_pick, picked, auto_strength, auto_score, auto_cov, auto_gap, gated = _apply_evidence_gate(
                ok_pick=ok_pick,
                picked=picked,
                auto_strength=auto_strength,
                auto_score=auto_score,
                auto_cov=auto_cov,
                auto_gap=auto_gap,
                evidence_level=ev_level,
                strong_eq=strong_eq,
                cands_all=cands_all,
            )
            decision = _resolve_decision_name(
                ok_pick=ok_pick,
                picked=picked,
                auto_strength=auto_strength,
                ui_n=ui_n,
            )
            payload = _build_decision_result(
                ok_pick=ok_pick,
                picked=picked,
                auto_strength=auto_strength,
                decision=decision,
                decision_code=decision_code,
                cands_all=cands_all,
                auto_score=auto_score,
                auto_cov=auto_cov,
                auto_gap=auto_gap,
                gated=gated,
                evidence_level=ev_level,
                evidence_level_desc=evidence_level_desc,
            )

    return build_candidate_decision_payload(**payload)


__all__ = ["decide_best_candidate", "run_initial_decision_rules"]
