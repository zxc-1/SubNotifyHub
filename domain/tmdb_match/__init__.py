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

from .autopick import should_auto_pick
from .fingerprint import make_series_fingerprints, make_title_fingerprint
from .norm import extract_tmdb_id_from_text, normalize_title, zh_to_simplified, zh_to_traditional, zh_variants
from .scoring import score_candidate, score_candidate_meta
from .similarity import compute_idf_weights, key_tokens, match_meta, title_similarity
from .types import Candidate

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


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
