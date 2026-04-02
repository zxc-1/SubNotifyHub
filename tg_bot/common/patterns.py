"""Regex patterns shared across tg_bot modules.

NOTE:
Some patterns are shared by non-tg_bot layers (e.g. integrations). Those live in
:mod:`core.patterns` and :mod:`domain.utils.patterns` and are imported here for convenience / backwards compatibility.
"""

from __future__ import annotations

import re

from core.patterns import ED2K_RE, MAGNET_RE, SHARE_RE, URL_RE  # re-export
from domain.utils.patterns import TMDB_EXPLICIT_RE  # re-export

__all__ = ["ED2K_RE", "MAGNET_RE", "SHARE_RE", "URL_RE", "TMDB_EXPLICIT_RE", "TMDB_RE"]


# Accept: tmdb:12345 / tmdb_id=12345 / tmdb-12345 / [tmdb-12345] / tmdb12345
TMDB_RE = re.compile(
    r"(?:\b(?:tmdb_id|tmdb)\b\s*[:=_-]?\s*(\d{3,10})|\[\s*tmdb\s*[-_ ]\s*(\d{3,10})\s*\])",
    re.I,
)
