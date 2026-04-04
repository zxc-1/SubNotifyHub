"""TMDB match helpers (mediahelp sub-slice facade).

Design goal:
- No star-imports.
- Explicit, stable public surface.
- Keep old import path, but resolve exports from canonical integrations layer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from integrations.tmdb_match import (
        Candidate as Candidate,
    )
    from integrations.tmdb_match import (
        detect_tv_hint as detect_tv_hint,
    )
    from integrations.tmdb_match import (
        extract_imdb_id_from_text as extract_imdb_id_from_text,
    )
    from integrations.tmdb_match import (
        extract_tmdb_id_from_text as extract_tmdb_id_from_text,
    )
    from integrations.tmdb_match import (
        fetch_tmdb_detail as fetch_tmdb_detail,
    )
    from integrations.tmdb_match import (
        find_by_external_id as find_by_external_id,
    )
    from integrations.tmdb_match import (
        guess_tmdb_from_filename as guess_tmdb_from_filename,
    )
    from integrations.tmdb_match import (
        make_series_fingerprints as make_series_fingerprints,
    )
    from integrations.tmdb_match import (
        make_title_fingerprint as make_title_fingerprint,
    )
    from integrations.tmdb_match import (
        normalize_title as normalize_title,
    )
    from integrations.tmdb_match import (
        parse_title_year_from_filename as parse_title_year_from_filename,
    )
    from integrations.tmdb_match import (
        score_candidate as score_candidate,
    )
    from integrations.tmdb_match import (
        score_candidate_meta as score_candidate_meta,
    )
    from integrations.tmdb_match import (
        search_candidates_via_tmdb as search_candidates_via_tmdb,
    )
    from integrations.tmdb_match import (
        should_auto_pick as should_auto_pick,
    )

    __all__ = [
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
    ]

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

if not TYPE_CHECKING:
    __all__ = sorted(_TMDB_EXPORTS)


def __getattr__(name: str):
    if name in _TMDB_EXPORTS:
        from integrations import tmdb_match

        return getattr(tmdb_match, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
