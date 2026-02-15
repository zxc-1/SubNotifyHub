"""Legacy import path for the share TMDB resolver.

The implementation now lives in `tg_bot.features.share.resolver.usecase`.
"""

from .resolver.usecase import _resolve_tmdb_for_share

__all__ = ["_resolve_tmdb_for_share"]
