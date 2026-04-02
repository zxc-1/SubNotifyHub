"""Pure TMDB matching logic (no I/O).

This package contains deterministic parts of TMDB matching:

- title normalization
- token similarity / scoring
- fingerprints
- auto-pick heuristics

All network I/O (TMDB API calls, caching, settings access) must live outside
this package (typically in :mod:`integrations`).
"""

from __future__ import annotations

from importlib import import_module

__all__ = [
    "Candidate",
    "extract_tmdb_id_from_text",
    "normalize_title",
    "zh_to_simplified",
    "zh_to_traditional",
    "zh_variants",
    "make_series_fingerprints",
    "make_title_fingerprint",
    "key_tokens",
    "compute_idf_weights",
    "match_meta",
    "title_similarity",
    "score_candidate_meta",
    "score_candidate",
    "should_auto_pick",
]

_EXPORT_MAP = {
    "Candidate": ".types",
    "extract_tmdb_id_from_text": ".norm",
    "normalize_title": ".norm",
    "zh_to_simplified": ".norm",
    "zh_to_traditional": ".norm",
    "zh_variants": ".norm",
    "make_series_fingerprints": ".fingerprint",
    "make_title_fingerprint": ".fingerprint",
    "key_tokens": ".similarity",
    "compute_idf_weights": ".similarity",
    "match_meta": ".similarity",
    "title_similarity": ".similarity",
    "score_candidate_meta": ".scoring",
    "score_candidate": ".scoring",
    "should_auto_pick": ".autopick",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
