"""TMDB helpers package.

This package contains TMDB matching / guessing utilities.
Public API mirrors the former `tg_bot.tmdb_match` module surface.

Design goal:
- No star-imports.
- Explicit, stable public surface.
"""

from __future__ import annotations

from importlib import import_module

__all__ = [
    "Candidate",
    "IMDB_ID_RE",
    "detect_tv_hint",
    "dump_candidates_for_storage",
    "extract_imdb_id_from_text",
    "extract_tmdb_id_from_text",
    "fetch_tmdb_alias_titles",
    "fetch_tmdb_detail",
    "fetch_tv_season_episode_count",
    "find_by_external_id",
    "guess_tmdb_from_filename",
    "has_tv_hints",
    "load_candidates_from_storage",
    "logger",
    "make_title_fingerprint",
    "make_series_fingerprints",
    "normalize_title",
    "parse_title_year_from_filename",
    "score_candidate",
    "score_candidate_meta",
    "search_candidates_via_tmdb",
    "should_auto_pick",
]


def _tmdb_match_module():
    return import_module(".tmdb_match", __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_tmdb_match_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
