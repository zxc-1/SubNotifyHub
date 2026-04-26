"""Callback route table for the Telegram bot dispatcher.

This module keeps the callback routing table in one place.

Implementation:
- Built-in routes (job callbacks) are defined here.
- Feature routes are registered via tg_bot.app.feature_registry (table-driven).
"""

from __future__ import annotations

from importlib import import_module
from typing import Any, Sequence


def _job_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.JOB)


def _feature_registry_module():
    return import_module("tg_bot.app.feature_registry")


def _callback_router_module():
    return import_module("tg_bot.common.callback_router")


def _job_callbacks_module():
    return import_module("tg_bot.common.job_callbacks")


def prefix_route(*args: Any, **kwargs: Any) -> Any:
    return _callback_router_module().prefix_route(*args, **kwargs)


def _job_callback_handler():
    return _job_callbacks_module().on_job_callback


def _build_feature_routes(*, builtin_routes: Sequence[Any]) -> list[Any]:
    return _feature_registry_module().build_callback_routes(builtin_routes=builtin_routes)


def build_callback_routes() -> list[Any]:
    """Return the ordered callback route table (first match wins)."""
    builtin = [
        prefix_route(_job_cb_prefix(), _job_callback_handler(), name="job"),
    ]
    return _build_feature_routes(builtin_routes=builtin)


__all__ = ["build_callback_routes"]
