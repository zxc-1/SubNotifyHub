"""Share TMDB resolver package.

This package contains the refactored implementation of TMDB resolution for 115 share links.
Public API (compat): `_resolve_tmdb_for_share`.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import usecase as _usecase

    _resolve_tmdb_for_share = _usecase._resolve_tmdb_for_share

__all__ = ["_resolve_tmdb_for_share"]


def _usecase_module():
    return import_module(".usecase", __name__)


def __getattr__(name: str):
    if name == "_resolve_tmdb_for_share":
        return _usecase_module()._resolve_tmdb_for_share
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
