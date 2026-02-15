"""DEPRECATED: Use core.http.clients instead.

This module is maintained for backward compatibility only.
Please update your imports to use the new path:

    # Old (deprecated):
    from core.http_clients import get_http_client, create_http_client

    # New (recommended):
    from core.http import get_http_client, create_http_client
"""

from __future__ import annotations

import warnings

# Public API re-exports (stable)
from core.http.clients import close_http_client, create_http_client, get_http_client

# Best-effort internal symbol re-exports (legacy callers).
# These are NOT part of the public API and may disappear; keep backward compat without breaking import.
try:
    from core.http.clients import _clients, _get_lock, _inject_trace_id, _locks, _loop_id, _make_client  # type: ignore
except Exception:  # pragma: no cover
    _clients = None
    _locks = None
    _loop_id = None
    _get_lock = None
    _inject_trace_id = None
    _make_client = None

warnings.warn(
    "Importing from 'core.http_clients' is deprecated. Use 'from core.http import get_http_client, create_http_client' instead.",
    DeprecationWarning,
    stacklevel=2,
)

__all__ = [
    "get_http_client",
    "create_http_client",
    "close_http_client",
    # Internal (best-effort)
    "_clients",
    "_locks",
    "_loop_id",
    "_get_lock",
    "_inject_trace_id",
    "_make_client",
]
