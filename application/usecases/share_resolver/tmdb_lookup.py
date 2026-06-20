"""TMDB candidate generation for share->TMDB resolver."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional

from .ports_access import tmdb as _tmdb_factory


def tmdb():
    return _tmdb_factory()


def _pre_resolve_module():
    return import_module("application.usecases.share_resolver.pre_resolve")


def _tmdb_candidate_flow_module():
    return import_module("application.usecases.share_resolver.tmdb_candidate_flow")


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
    """Delegate pre-resolve stage to the dedicated module."""
    return await _pre_resolve_module().pre_resolve_from_names_and_caches(
        q_title=q_title,
        q_year=q_year,
        season_hint_eff=season_hint_eff,
        tvish=tvish,
        vc_reliable=vc_reliable,
        video_count=video_count,
        hints2=hints2,
        filename=filename,
        hint_name=hint_name,
        share_title=share_title,
        dir_path=dir_path,
        force_mt=force_mt,
        cached_weak=cached_weak,
        decision_trace=decision_trace,
    )


async def build_candidate_sets(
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
) -> Dict[str, Any]:
    """Delegate staged candidate building to the exact-name flow module."""
    return await _tmdb_candidate_flow_module().build_candidate_sets(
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
        tmdb_factory=tmdb,
    )
