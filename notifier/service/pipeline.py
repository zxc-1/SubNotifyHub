from __future__ import annotations

"""Notification pipeline entrypoints.

This module is intentionally kept thin: it wires stage functions together and
re-exports them for backward compatibility.

Stages are split into:
- pipeline_extract.py
- pipeline_enrich.py
- pipeline_render.py
- pipeline_covers.py
- pipeline_content.py

"""

from notifier.service.pipeline_extract import extract_meta
from notifier.service.pipeline_enrich import enrich
from notifier.service.pipeline_render import render_step
from notifier.service.pipeline_covers import resolve_covers
from notifier.service.pipeline_content import build_content

__all__ = [
    "extract_meta",
    "enrich",
    "render_step",
    "resolve_covers",
    "build_content",
]
