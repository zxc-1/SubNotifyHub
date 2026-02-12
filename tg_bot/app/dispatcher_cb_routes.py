from __future__ import annotations

"""Callback route table for the Telegram bot dispatcher.

This module keeps the callback routing table in one place.

Implementation:
- Built-in routes (job callbacks) are defined here.
- Feature routes are registered via tg_bot.app.feature_registry (table-driven).
"""

from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.common.callback_router import prefix_route
from tg_bot.common.job_callbacks import on_job_callback

from tg_bot.app.feature_registry import build_callback_routes as _build_feature_routes


def build_callback_routes():
    """Return the ordered callback route table (first match wins)."""
    builtin = [
        prefix_route(CBPrefix.JOB, on_job_callback, name="job"),
    ]
    return _build_feature_routes(builtin_routes=builtin)


__all__ = ["build_callback_routes"]
