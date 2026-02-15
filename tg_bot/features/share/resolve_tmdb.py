"""TMDB resolving for share links (compat facade).

The full resolver implementation lives in `resolve_tmdb_core.py`.
This file keeps the stable import path used by other modules.
"""

from .resolver.usecase import _resolve_tmdb_for_share

__all__ = ["_resolve_tmdb_for_share"]
