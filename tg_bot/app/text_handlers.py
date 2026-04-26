"""Compatibility facade for text message handlers.

Historically this module contained all parsing/routing logic for incoming
messages. It has been split into smaller modules:

- tg_bot.app.router: orchestration / URL-set routing
- tg_bot.app.parse_urls: telegra resolution + URL set normalization
- tg_bot.app.handlers_share: share-related flows
- tg_bot.app.handlers_cloud115: 115 offline + QR login
- tg_bot.app.handlers_misc: http_other summary

The public API of this module is preserved for backward compatibility.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:

    async def handle_plain_text(*args: Any, **kwargs: Any) -> Any: ...
    async def handle_url_sets(*args: Any, **kwargs: Any) -> Any: ...
    async def handle_share_need_tmdb(*args: Any, **kwargs: Any) -> Any: ...
    async def handle_share(*args: Any, **kwargs: Any) -> Any: ...
    async def handle_cloud115_offline(*args: Any, **kwargs: Any) -> Any: ...
    async def handle_cloud115_qrcode_login(*args: Any, **kwargs: Any) -> Any: ...


__all__ = [
    "handle_plain_text",
    "handle_url_sets",
    "handle_share_need_tmdb",
    "handle_share",
    "handle_cloud115_offline",
    "handle_cloud115_qrcode_login",
]


def __getattr__(name: str):
    if name in {"handle_plain_text", "handle_url_sets"}:
        return getattr(import_module("tg_bot.app.router"), name)
    if name in {"handle_share_need_tmdb", "handle_share"}:
        return getattr(import_module("tg_bot.app.handlers_share"), name)
    if name in {"handle_cloud115_offline", "handle_cloud115_qrcode_login"}:
        return getattr(import_module("tg_bot.app.handlers_cloud115"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
