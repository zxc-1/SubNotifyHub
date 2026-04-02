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

from importlib import import_module

__all__ = [
    "ParserRegistry",
    "default_registry",
    "register",
    "get",
    "list_registered",
    "is_registered",
]


def _parser_registry_module():
    return import_module(".parser_registry", __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_parser_registry_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
