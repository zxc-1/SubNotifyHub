from __future__ import annotations

"""HTTP-other feature: UI composition helpers (text/keyboard builders).

This file is kept for backward compatibility with older imports.
Actual implementation lives in:
- http_other_ui.py (keyboards)
- http_other_parse.py (rendering)
"""

from .http_other_ui import (
    _build_summary_keyboard,
    _build_preview_keyboard,
    _build_plan_keyboard,
)

from .http_other_parse import (
    _render_summary_text,
    _render_preview_text,
    _render_plan_text,
)

__all__ = [
    "_build_summary_keyboard",
    "_build_preview_keyboard",
    "_build_plan_keyboard",
    "_render_summary_text",
    "_render_preview_text",
    "_render_plan_text",
]
