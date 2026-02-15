"""Cloud115 login flows.

This module provides a small, reusable entrypoint for initiating 115 QR login.
Telegram-side UI/callback handlers remain in :mod:`tg_bot.features.cloud115.qr_login`.
"""

from __future__ import annotations

from typing import Any, Dict

from integrations.cloud115.qrcode import start_qrcode_login as _start_qrcode_login
from ports.settings_provider import get_settings


async def start_qrcode_login() -> Dict[str, Any]:
    """Start 115 QR login using the configured app binding."""
    s = get_settings()
    app = str(getattr(s, "CLOUD115_QR_APP", "alipaymini") or "alipaymini").strip() or "alipaymini"
    return await _start_qrcode_login(app=app)


__all__ = ["start_qrcode_login"]
