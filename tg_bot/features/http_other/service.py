"""Compatibility facade for http_other.

The implementation has been split into:
- http_other_usecase.py (orchestration)
- http_other_parse.py (pure helpers)
- http_other_ui.py (keyboards)
"""

from __future__ import annotations

from .http_other_usecase import (  # noqa: F401
    HTTP_OTHER_CB_PREFIX,
    process_http_other_callback,
    send_http_other_summary,
)

__all__ = [
    "HTTP_OTHER_CB_PREFIX",
    "send_http_other_summary",
    "process_http_other_callback",
]
