"""Thin wrapper for staged TMDB candidate building."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional

from .ports_access import tmdb


def _tmdb_lookup_parts_module():
    return import_module("application.usecases.share_resolver.tmdb_lookup_parts")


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
    return await _tmdb_lookup_parts_module().build_candidate_sets_flow(
        hints_main=hints_main,
        hints_msg=hints_msg,
        hints_extra=hints_extra,
        hints2=hints2,
        q_title=q_title,
        q_year=q_year,
        force_mt=force_mt,
        season_hint_eff=season_hint_eff,
        episode_set=episode_set,
        cached_fp_tid=cached_fp_tid,
        seed_candidates=seed_candidates,
        tmdb_factory=tmdb_factory or tmdb,
    )
