"""HTTP-other (H) feature slice (facade).

Stable public surface for the dispatcher.
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import Any, Dict, List, Optional

HTTP_OTHER_CB_PREFIX: str


def _callbacks_module() -> ModuleType:
    return import_module("tg_bot.features.http_other.callbacks")


def _handlers_module() -> ModuleType:
    return import_module("tg_bot.features.http_other.handlers")


async def process_http_other_callback(cb: Dict[str, Any]) -> None:
    return await _callbacks_module().process_http_other_callback(cb)


async def send_http_other_summary(
    chat_id: int,
    user_id: int,
    *,
    share_urls: List[str],
    http_other_urls: List[str],
    http_other_ctx: Optional[Dict[str, str]] = None,
    tmdb_id: Optional[int] = None,
    season: Optional[int] = None,
    hint_text: Optional[str] = None,
    wp_path_id: Optional[int] = None,
) -> None:
    return await _handlers_module().send_http_other_summary(
        chat_id,
        user_id,
        share_urls=share_urls,
        http_other_urls=http_other_urls,
        http_other_ctx=http_other_ctx,
        tmdb_id=tmdb_id,
        season=season,
        hint_text=hint_text,
        wp_path_id=wp_path_id,
    )


__all__ = [
    "HTTP_OTHER_CB_PREFIX",
    "process_http_other_callback",
    "send_http_other_summary",
]


def __getattr__(name: str):
    if name == "HTTP_OTHER_CB_PREFIX":
        return _callbacks_module().HTTP_OTHER_CB_PREFIX
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


def register_callbacks(reg) -> None:
    reg.add_prefix(_callbacks_module().HTTP_OTHER_CB_PREFIX, process_http_other_callback, name="http_other")
