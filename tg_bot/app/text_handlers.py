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

from typing import Any, Dict

from .router import handle_plain_text, handle_url_sets
from .handlers_share import handle_share_need_tmdb, handle_share
from .handlers_cloud115 import handle_cloud115_offline, handle_cloud115_qrcode_login

__all__ = [
    "handle_plain_text",
    "handle_url_sets",
    "handle_share_need_tmdb",
    "handle_share",
    "handle_cloud115_offline",
    "handle_cloud115_qrcode_login",
]
