"""TMDB helpers package.

This package contains TMDB matching / guessing utilities.
Public API mirrors the former `tg_bot.tmdb_match` module surface.

Design goal:
- No star-imports.
- Explicit, stable public surface.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import tmdb_match as _tmdb_match

    Candidate = _tmdb_match.Candidate
    IMDB_ID_RE = _tmdb_match.IMDB_ID_RE
    detect_tv_hint = _tmdb_match.detect_tv_hint
    dump_candidates_for_storage = _tmdb_match.dump_candidates_for_storage
    extract_imdb_id_from_text = _tmdb_match.extract_imdb_id_from_text
    extract_tmdb_id_from_text = _tmdb_match.extract_tmdb_id_from_text
    fetch_tmdb_alias_titles = _tmdb_match.fetch_tmdb_alias_titles
    fetch_tmdb_detail = _tmdb_match.fetch_tmdb_detail
    fetch_tv_season_episode_count = _tmdb_match.fetch_tv_season_episode_count
    find_by_external_id = _tmdb_match.find_by_external_id
    guess_tmdb_from_filename = _tmdb_match.guess_tmdb_from_filename
    has_tv_hints = _tmdb_match.has_tv_hints
    load_candidates_from_storage = _tmdb_match.load_candidates_from_storage
    logger = _tmdb_match.logger
    make_title_fingerprint = _tmdb_match.make_title_fingerprint
    make_series_fingerprints = _tmdb_match.make_series_fingerprints
    normalize_title = _tmdb_match.normalize_title
    parse_title_year_from_filename = _tmdb_match.parse_title_year_from_filename
    score_candidate = _tmdb_match.score_candidate
    score_candidate_meta = _tmdb_match.score_candidate_meta
    search_candidates_via_tmdb = _tmdb_match.search_candidates_via_tmdb
    should_auto_pick = _tmdb_match.should_auto_pick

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
