"""HTTP-other feature: UI composition helpers (text/keyboard builders).

This file is kept for backward compatibility with older imports.
Actual implementation lives in:
- http_other_ui.py (keyboards)
- http_other_parse.py (rendering)
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:

    def _build_summary_keyboard(*args, **kwargs): ...
    def _build_preview_keyboard(*args, **kwargs): ...
    def _build_plan_keyboard(*args, **kwargs): ...
    def _render_summary_text(*args, **kwargs): ...
    def _render_preview_text(*args, **kwargs): ...
    def _render_plan_text(*args, **kwargs): ...


_PARSE_EXPORTS = {
    "_render_summary_text",
    "_render_preview_text",
    "_render_plan_text",
}

_UI_EXPORTS = {
    "_build_summary_keyboard",
    "_build_preview_keyboard",
    "_build_plan_keyboard",
}

__all__ = [
    "_build_summary_keyboard",
    "_build_preview_keyboard",
    "_build_plan_keyboard",
    "_render_summary_text",
    "_render_preview_text",
    "_render_plan_text",
]


def _parse_module():
    return import_module("tg_bot.features.http_other.http_other_parse")


def _ui_module():
    return import_module("tg_bot.features.http_other.http_other_ui")


def __getattr__(name: str):
    if name in _PARSE_EXPORTS:
        return getattr(_parse_module(), name)
    if name in _UI_EXPORTS:
        return getattr(_ui_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
