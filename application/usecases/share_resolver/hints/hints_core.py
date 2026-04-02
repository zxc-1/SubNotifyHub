# -*- coding: utf-8 -*-
"""Thin wrapper for hint pack helper functions."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional

from ..ports_access import tmdb
from .hints_validation import clean_hints


def _hints_support_module():
    return import_module("application.usecases.share_resolver.hints.hints_support")


def _hints_pack_flow_module():
    return import_module("application.usecases.share_resolver.hints_pack_flow")


def _get_tmdb_matcher():
    return _hints_support_module()._get_tmdb_matcher(tmdb_factory=tmdb)


def _extract_message_state(
    *,
    share_url: str,
    hint_text: Optional[str],
    hint_text_raw: Optional[str],
) -> Dict[str, Any]:
    return _hints_support_module()._extract_message_state(
        share_url=share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
    )


def _collect_best_evidence(
    *,
    best: Optional[Dict[str, Any]],
    hints_main: List[str],
    hints_extra: List[str],
) -> Dict[str, Any]:
    return _hints_support_module()._collect_best_evidence(
        best=best,
        hints_main=hints_main,
        hints_extra=hints_extra,
    )


def _resolve_query_title_year(**kwargs: Any) -> Any:
    return _hints_support_module()._resolve_query_title_year(**kwargs)


def _collect_evidence_texts(items: List[Any]) -> List[str]:
    return _hints_support_module()._collect_evidence_texts(items)


def _derive_episode_metrics(**kwargs: Any) -> Dict[str, Any]:
    return _hints_support_module()._derive_episode_metrics(**kwargs)


def _determine_force_media_type(**kwargs: Any) -> Optional[str]:
    return _hints_support_module()._determine_force_media_type(**kwargs)


def _compute_evidence_level(**kwargs: Any) -> Any:
    return _hints_support_module()._compute_evidence_level(**kwargs)


def _maybe_promote_single_video_evidence(**kwargs: Any) -> Any:
    return _hints_support_module()._maybe_promote_single_video_evidence(**kwargs)


def _extract_subtitle_group_info(evidence_texts: List[str]) -> Any:
    return _hints_support_module()._extract_subtitle_group_info(evidence_texts)


def _build_hint_pack_impl(**kwargs: Any) -> Dict[str, Any]:
    return _hints_support_module()._build_hint_pack_impl(tmdb_factory=tmdb, **kwargs)


def build_hint_pack_payload(**kwargs: Any) -> Dict[str, Any]:
    return _build_hint_pack_impl(**kwargs)


def build_hint_pack(
    *,
    share_url: str,
    hint_text: Optional[str],
    hint_text_raw: Optional[str] = None,
    season_hint: Optional[int],
    best: Optional[Dict[str, Any]],
    evidence_temp_unavailable: bool = False,
    evidence_weak: bool = False,
) -> Dict[str, Any]:
    return _hints_pack_flow_module().build_hint_pack(
        share_url=share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        best=best,
        evidence_temp_unavailable=evidence_temp_unavailable,
        evidence_weak=evidence_weak,
    )


__all__ = [
    "clean_hints",
]
