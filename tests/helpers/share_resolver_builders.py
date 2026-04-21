from __future__ import annotations

from types import SimpleNamespace
from typing import Any


def build_finalize_branch_payload_expectation(
    *,
    kind: str,
    tmdb_id: int,
    media_type: str,
    from_source: str,
    note: str,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "tmdb_id": tmdb_id,
        "media_type": media_type,
        "from_source": from_source,
        "note": note,
        "finish_tmdb_id": tmdb_id,
        "finish_media_type": media_type,
    }


def build_autopick_context_payload(
    *,
    evidence_level: int,
    selected_hints_count: int,
    has_main_hint: bool,
    support_count: int,
    support_main: int,
    support_weight: int,
    standard_rate: float,
    episode_count: int,
    episode_score: float,
    count_mismatch: bool,
    query_title: str,
    query_year: int | None,
    force_media_type: str | None = None,
    video_samples: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "evidence_level": evidence_level,
        "selected_hints_count": selected_hints_count,
        "has_main_hint": has_main_hint,
        "support_count": support_count,
        "support_main": support_main,
        "support_weight": support_weight,
        "standard_rate": standard_rate,
        "episode_count": episode_count,
        "episode_score": episode_score,
        "count_mismatch": count_mismatch,
        "query_title": query_title,
        "query_year": query_year,
        "force_media_type": force_media_type,
        "video_samples": video_samples or [],
    }


def build_crawler_admin_request() -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))


__all__ = [
    "build_autopick_context_payload",
    "build_crawler_admin_request",
    "build_finalize_branch_payload_expectation",
]
