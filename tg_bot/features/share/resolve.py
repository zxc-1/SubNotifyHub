"""Share feature: resolve entrypoints (compat wrapper).

This module mirrors tg_bot/share_flow_resolve.py but lives under tg_bot.features.share.
"""

from __future__ import annotations

from .resolve_no_tmdb import handle_share_without_tmdb  # noqa: F401
from .resolve_tmdb import _resolve_tmdb_for_share  # noqa: F401
from .service import handle_share_link  # noqa: F401

__all__ = ["handle_share_link", "handle_share_without_tmdb", "_resolve_tmdb_for_share"]
