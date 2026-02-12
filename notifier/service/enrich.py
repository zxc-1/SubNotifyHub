from __future__ import annotations

"""Enrich helper functions.

This module is a compatibility facade. Implementation is split by responsibility:
- enrich_covers.py: cover/background resolve + optional Emby refetch
- enrich_region_lang.py: region/language guessers (pure)
- enrich_merge.py: merge strategies (pure)
- enrich_fetch.py: thin wrappers around external fetches
"""

from notifier.service.enrich_covers import (
    _ensure_covers_with_optional_refetch,
    _resolve_cover,
    _resolve_poster_and_fanart,
)
from notifier.service.enrich_region_lang import (
    _guess_language,
    _guess_region_bucket,
    _map_language_from_string,
    _map_to_region_bucket_from_string,
)
from notifier.service.enrich_merge import _fill_actors_from_tmdb, _merge_nfo_into_local
from notifier.service.enrich_fetch import fetch_tmdb, load_mediainfo

__all__ = [
    "_ensure_covers_with_optional_refetch",
    "_resolve_poster_and_fanart",
    "_resolve_cover",
    "_guess_region_bucket",
    "_map_to_region_bucket_from_string",
    "_guess_language",
    "_map_language_from_string",
    "_merge_nfo_into_local",
    "_fill_actors_from_tmdb",
    "fetch_tmdb",
    "load_mediainfo",
]
