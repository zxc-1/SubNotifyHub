"""Inbound source parsing (P2).

A *source* is any system that emits inbound events, e.g. Emby webhook, Jellyfin,
or custom bridges.

This package provides a registry-based parsing layer so the runtime pipeline can
be:

  source -> parser -> pipeline(steps) -> renderer -> channels

Only the built-in 'emby' parser is shipped by default; plugins can register
additional parsers.
"""

from __future__ import annotations

from .parser_registry import ParserRegistry, default_registry, get, is_registered, list_registered, register

__all__ = [
    "ParserRegistry",
    "default_registry",
    "register",
    "get",
    "list_registered",
    "is_registered",
]
