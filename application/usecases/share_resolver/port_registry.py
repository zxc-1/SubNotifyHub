from __future__ import annotations

from ports.share115 import Share115Gateway
from ports.tmdb_matcher import TmdbMatcher

_tmdb_matcher: TmdbMatcher | None = None
_share115_gateway: Share115Gateway | None = None


def set_tmdb_matcher(matcher: TmdbMatcher | None) -> None:
    global _tmdb_matcher
    _tmdb_matcher = matcher


def get_tmdb_matcher() -> TmdbMatcher | None:
    return _tmdb_matcher


def set_share115_gateway(gateway: Share115Gateway | None) -> None:
    global _share115_gateway
    _share115_gateway = gateway


def get_share115_gateway() -> Share115Gateway | None:
    return _share115_gateway


def clear_ports() -> None:
    set_tmdb_matcher(None)
    set_share115_gateway(None)
