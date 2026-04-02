"""Canonical owner for legacy integration pipeline logic."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional

from .autopick import build_autopick_context_from_dict
from .evidence_level import compute_evidence_level
from .flow_types import hint_pack_state_from_payload
from .observability import DecisionTrace, build_debug_response
from .scoring import compute_collision_risk
from .stage_strategy import detect_bilingual_evidence


def _hints_detection_module():
    return import_module("application.usecases.share_resolver.hints.hints_detection")


def detect_multi_season_markers(
    share_title: str,
    filename: str,
    video_samples: List[str],
) -> Dict[str, Any]:
    """Canonical content-detection adapter for integration flow."""
    result = _hints_detection_module()._detect_multi_season_markers([share_title, filename, *(video_samples or [])])
    return {
        "is_multi_season": bool(result.get("is_multi_season")),
        "seasons": list(result.get("seasons") or []),
        "preferred_season": result.get("recommended_season"),
    }


def detect_mixed_content(
    share_title: str,
    filename: str,
    video_samples: List[str],
) -> Dict[str, Any]:
    """Canonical mixed-content adapter for integration flow."""
    result = _hints_detection_module()._detect_mixed_content([share_title, filename, *(video_samples or [])])
    return {
        "is_mixed": bool(result.get("is_mixed")),
        "has_movie_markers": bool(result.get("has_movie_markers")),
        "has_tv_markers": bool(result.get("has_tv_markers")),
    }


def detect_part_markers(
    share_title: str,
    filename: str,
) -> Dict[str, Any]:
    """Canonical part-marker adapter for integration flow."""
    result = _hints_detection_module()._detect_part_markers([share_title, filename])
    part_numbers = list(result.get("part_numbers") or [])
    return {
        "is_part_movie": bool(result.get("has_part_marker")),
        "part_number": part_numbers[0] if part_numbers else None,
    }


async def resolve_share_to_tmdb_optimized(
    *,
    share_code: str,
    receive_code: str,
    hint_pack: Dict[str, Any],
    cached_strong: Optional[Dict[str, Any]] = None,
    cached_weak: Optional[Dict[str, Any]] = None,
    file_sig: Optional[str] = None,
    debug_mode: bool = False,
) -> Dict[str, Any]:
    """Optimized TMDB resolution canonical owner for legacy integration facade."""
    del receive_code, cached_strong, cached_weak, file_sig

    trace = DecisionTrace()
    trace.append("start:optimized")

    hint_state = hint_pack_state_from_payload(hint_pack if isinstance(hint_pack, dict) else {})
    hints_main = list(hint_state.hints_main)
    hints_msg = list(hint_state.hints_msg)
    q_title = hint_state.q_title
    q_year = hint_state.q_year
    share_title = hint_state.share_title
    filename = hint_state.filename
    standard_rate = hint_state.standard_rate
    episode_set = list(hint_state.episode_set)
    count_mismatch = bool(hint_state.count_mismatch)
    video_samples = list(hint_state.video_samples)

    trace.start_stage("evidence_level")

    has_video_samples = bool(video_samples)
    video_sample_count = len(video_samples)
    has_episode_pattern = standard_rate >= 0.5 and len(episode_set) >= 2

    evidence_level, evidence_desc = compute_evidence_level(
        has_video_samples=has_video_samples,
        video_sample_count=video_sample_count,
        standard_rate=standard_rate,
        has_episode_pattern=has_episode_pattern,
        count_mismatch=count_mismatch,
    )

    trace.complete_stage(
        evidence_level=evidence_level,
        evidence_desc=evidence_desc,
        count_mismatch=count_mismatch,
    )

    trace.start_stage("content_detection")

    multi_season_info = detect_multi_season_markers(
        share_title=share_title,
        filename=filename,
        video_samples=video_samples,
    )
    is_multi_season = multi_season_info.get("is_multi_season", False)
    preferred_season = multi_season_info.get("preferred_season")

    mixed_content = detect_mixed_content(
        share_title=share_title,
        filename=filename,
        video_samples=video_samples,
    )
    is_mixed = mixed_content.get("is_mixed", False)

    part_info = detect_part_markers(share_title, filename)
    is_part_movie = part_info.get("is_part_movie", False)

    trace.complete_stage(
        is_multi_season=is_multi_season,
        preferred_season=preferred_season,
        is_mixed=is_mixed,
        is_part_movie=is_part_movie,
    )

    trace.start_stage("collision_risk")

    collision_result = compute_collision_risk(q_title)
    collision_risky = collision_result.get("collision_risky", False)
    collision_words = collision_result.get("matched_words", [])

    trace.complete_stage(
        collision_risky=collision_risky,
        collision_words=collision_words,
    )

    trace.start_stage("bilingual_detection")

    bilingual_result = detect_bilingual_evidence(
        hints_main=hints_main,
        hints_msg=hints_msg,
        share_title=share_title,
    )
    bilingual_evidence = bilingual_result.get("has_bilingual", False)

    trace.complete_stage(bilingual_evidence=bilingual_evidence)

    context = build_autopick_context_from_dict(
        {
            "evidence_level": evidence_level,
            "selected_hints_count": len(hints_main) + len(hints_msg),
            "has_main_hint": len(hints_main) > 0,
            "support_count": len(hints_main) + len(hints_msg),
            "support_main": len(hints_main),
            "support_weight": len(hints_main) * 2 + len(hints_msg),
            "standard_rate": standard_rate,
            "episode_count": len(episode_set),
            "episode_score": 0.0,
            "count_mismatch": count_mismatch,
            "query_title": q_title,
            "query_year": q_year,
            "force_media_type": None,
            "video_samples": video_samples,
        }
    )

    result = {
        "ok": True,
        "share_code": share_code,
        "evidence_level": evidence_level,
        "evidence_desc": evidence_desc,
        "collision_risky": collision_risky,
        "bilingual_evidence": bilingual_evidence,
        "is_multi_season": is_multi_season,
        "is_mixed_content": is_mixed,
        "is_part_movie": is_part_movie,
        "context": context.to_dict(),
        "decision_trace": trace.to_list(),
    }

    if debug_mode:
        result["debug"] = build_debug_response(
            cands_all=[],
            decision_trace=trace,
            hint_pack=hint_pack,
        )

    return result
