# -*- coding: utf-8 -*-
"""Hint extraction/cleaning for share TMDB resolver.

This package provides modular hint processing functionality:
- hints_validation: Hint validation and cleaning
- hints_detection: Content type detection (multi-season, mixed, part, regional)
- hints_extraction: Hint extraction from various sources
- hints_episode: Episode set extraction and processing
- hints_subtitle: Subtitle group detection and metadata
- hints_core: Main build_hint_pack function

All public functions are re-exported here for backward compatibility.
"""

from __future__ import annotations

from importlib import import_module

__all__ = [
    # Validation
    "_is_garbage_hint",
    "_is_generic_share_title",
    "_fast_hint_strong",
    "clean_hints",
    "pick_best_hint",
    # Detection
    "_detect_multi_season_markers",
    "_detect_mixed_content",
    "_detect_part_markers",
    "_detect_regional_version",
    # Extraction
    "_extract_share_fragment_hint",
    "_extract_batch_title",
    "_extract_strict_year",
    "_prioritize_video_samples",
    # Episode
    "_extract_episode_set",
    # Subtitle
    "SubtitleGroupInfo",
    "SUBTITLE_GROUPS",
    "detect_subtitle_group",
    "extract_all_subtitle_groups",
    "get_subtitle_group_quality_score",
    "is_anime_subtitle_group",
    # Core
    "build_hint_pack",
]

_EXPORT_MAP = {
    "_is_garbage_hint": ".hints_validation",
    "_is_generic_share_title": ".hints_validation",
    "_fast_hint_strong": ".hints_validation",
    "clean_hints": ".hints_validation",
    "pick_best_hint": ".hints_validation",
    "_detect_multi_season_markers": ".hints_detection",
    "_detect_mixed_content": ".hints_detection",
    "_detect_part_markers": ".hints_detection",
    "_detect_regional_version": ".hints_detection",
    "_extract_share_fragment_hint": ".hints_extraction",
    "_extract_batch_title": ".hints_extraction",
    "_extract_strict_year": ".hints_extraction",
    "_prioritize_video_samples": ".hints_extraction",
    "_extract_episode_set": ".hints_episode",
    "SubtitleGroupInfo": ".hints_subtitle",
    "SUBTITLE_GROUPS": ".hints_subtitle",
    "detect_subtitle_group": ".hints_subtitle",
    "extract_all_subtitle_groups": ".hints_subtitle",
    "get_subtitle_group_quality_score": ".hints_subtitle",
    "is_anime_subtitle_group": ".hints_subtitle",
    "build_hint_pack": ".hints_core",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
