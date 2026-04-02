"""Thin wrapper for candidate merge helpers."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional, Tuple


def _candidate_merge_parts_module():
    return import_module("application.usecases.share_resolver.candidate_merge_parts")


def merge_candidates(
    gmap: Dict[str, Dict[str, Any]],
    selected_hints: List[str],
    hint_sources: Dict[str, str],
) -> Dict[Tuple[int, str], Dict[str, Any]]:
    return _candidate_merge_parts_module().merge_candidates(
        gmap=gmap,
        selected_hints=selected_hints,
        hint_sources=hint_sources,
    )


def inject_seeds(
    merged: Dict[Tuple[int, str], Dict[str, Any]],
    seeds: List[Dict[str, Any]],
) -> None:
    return _candidate_merge_parts_module().inject_seeds(merged=merged, seeds=seeds)


def compute_top1_consensus(
    gmap: Dict[str, Dict[str, Any]],
    hint_sources: Dict[str, str],
) -> Dict[str, Tuple[int, str]]:
    return _candidate_merge_parts_module().compute_top1_consensus(
        gmap=gmap,
        hint_sources=hint_sources,
    )


def attach_top1_support(
    merged: Dict[Tuple[int, str], Dict[str, Any]],
    top1_by_hint: Dict[str, Tuple[int, str]],
    hint_sources: Dict[str, str],
) -> None:
    return _candidate_merge_parts_module().attach_top1_support(
        merged=merged,
        top1_by_hint=top1_by_hint,
        hint_sources=hint_sources,
    )


def apply_evidence_fusion(
    merged: Dict[Tuple[int, str], Dict[str, Any]],
    min_coverage: float = 0.55,
) -> None:
    return _candidate_merge_parts_module().apply_evidence_fusion(
        merged=merged,
        min_coverage=min_coverage,
    )


def build_candidate_list(
    merged: Dict[Tuple[int, str], Dict[str, Any]],
    sort_by_fused: bool = True,
) -> List[Dict[str, Any]]:
    return _candidate_merge_parts_module().build_candidate_list(
        merged=merged,
        sort_by_fused=sort_by_fused,
    )


def merge_and_score(
    gmap: Dict[str, Dict[str, Any]],
    selected_hints: List[str],
    hint_sources: Dict[str, str],
    seeds: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    return _candidate_merge_parts_module().merge_and_score(
        gmap=gmap,
        selected_hints=selected_hints,
        hint_sources=hint_sources,
        seeds=seeds,
    )


def apply_year_affinity_bias(
    candidates: List[Dict[str, Any]],
    year_ref: Optional[int],
    strict_year: Optional[int] = None,
) -> None:
    return _candidate_merge_parts_module().apply_year_affinity_bias(
        candidates=candidates,
        year_ref=year_ref,
        strict_year=strict_year,
    )


def apply_title_cache_bias(
    candidates: List[Dict[str, Any]],
    cached_fp_tid: Optional[int],
    bias: float = 0.06,
) -> None:
    return _candidate_merge_parts_module().apply_title_cache_bias(
        candidates=candidates,
        cached_fp_tid=cached_fp_tid,
        bias=bias,
    )


def apply_sequel_penalty(
    candidates: List[Dict[str, Any]],
    query_title: str,
    compute_penalty_fn: Any,
) -> None:
    return _candidate_merge_parts_module().apply_sequel_penalty(
        candidates=candidates,
        query_title=query_title,
        compute_penalty_fn=compute_penalty_fn,
    )


def sort_by_fused_score(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return _candidate_merge_parts_module().sort_by_fused_score(candidates=candidates)


def apply_anime_bonus(
    candidates: List[Dict[str, Any]],
    anime_evidence: Dict[str, Any],
    query_title: str,
    compute_bonus_fn: Any,
    title_similarity_fn: Any,
) -> None:
    return _candidate_merge_parts_module().apply_anime_bonus(
        candidates=candidates,
        anime_evidence=anime_evidence,
        query_title=query_title,
        compute_bonus_fn=compute_bonus_fn,
        title_similarity_fn=title_similarity_fn,
    )


async def apply_alias_bonus(
    candidates: List[Dict[str, Any]],
    alias_evidence: Dict[str, Any],
    query_title: str,
    compute_bonus_fn: Any,
    title_similarity_fn: Any,
) -> None:
    return await _candidate_merge_parts_module().apply_alias_bonus(
        candidates=candidates,
        alias_evidence=alias_evidence,
        query_title=query_title,
        compute_bonus_fn=compute_bonus_fn,
        title_similarity_fn=title_similarity_fn,
    )


__all__ = [
    "merge_candidates",
    "inject_seeds",
    "compute_top1_consensus",
    "attach_top1_support",
    "apply_evidence_fusion",
    "build_candidate_list",
    "merge_and_score",
    "apply_year_affinity_bias",
    "apply_title_cache_bias",
    "apply_sequel_penalty",
    "sort_by_fused_score",
    "apply_anime_bonus",
    "apply_alias_bonus",
]
