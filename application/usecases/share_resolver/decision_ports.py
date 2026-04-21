from __future__ import annotations

from .gateways import tmdb_detail_safe
from .ports_access import tmdb as _ports_tmdb


def _tmdb_matcher():
    return _ports_tmdb()


__all__ = ["_tmdb_matcher", "tmdb_detail_safe"]
