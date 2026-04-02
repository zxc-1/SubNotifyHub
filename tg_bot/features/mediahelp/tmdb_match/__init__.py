"""TMDB match helpers (mediahelp sub-slice facade).

Design goal:
- No star-imports.
- Explicit, stable public surface.
- Keep old import path, but resolve exports from canonical integrations layer.
"""

from __future__ import annotations

_TMDB_EXPORTS = {
    "Candidate",
    "detect_tv_hint",
    "extract_imdb_id_from_text",
    "extract_tmdb_id_from_text",
    "fetch_tmdb_detail",
    "find_by_external_id",
    "guess_tmdb_from_filename",
    "make_series_fingerprints",
    "make_title_fingerprint",
    "normalize_title",
    "parse_title_year_from_filename",
    "score_candidate",
    "score_candidate_meta",
    "search_candidates_via_tmdb",
    "should_auto_pick",
}

__all__ = sorted(_TMDB_EXPORTS)


def __getattr__(name: str):
    if name in _TMDB_EXPORTS:
        from integrations import tmdb_match

        return getattr(tmdb_match, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
