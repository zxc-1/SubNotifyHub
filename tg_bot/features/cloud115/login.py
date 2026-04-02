"""Cloud115 login flows.

This module provides a small, reusable entrypoint for initiating 115 QR login.
Telegram-side UI/callback handlers remain in :mod:`tg_bot.features.cloud115.qr_login`.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from integrations.cloud115.qrcode import exchange_qrcode_for_cookie as _exchange_qrcode_for_cookie
from integrations.cloud115.qrcode import poll_qrcode_status as _poll_qrcode_status
from integrations.cloud115.qrcode import start_qrcode_login as _start_qrcode_login
from integrations.cloud115.runtime_config import configure_cloud115_runtime
from ports.settings_provider import get_settings
from settings.retries import RetryCategory, get_retry_config
from settings.timeouts import TimeoutCategory, get_timeout
from settings.urls import URLCategory, get_url


def _configure_login_runtime() -> None:
    retry_cfg = get_retry_config(RetryCategory.EXTERNAL_SERVICE)
    configure_cloud115_runtime(
        qrcode_base_url=get_url(URLCategory.CLOUD115_QRCODE),
        passport_base_url=get_url(URLCategory.CLOUD115_PASSPORT),
        referer_url=get_url(URLCategory.CLOUD115_REFERER),
        cloud115_timeout_s=get_timeout(TimeoutCategory.CLOUD115_API),
        http_default_timeout_s=get_timeout(TimeoutCategory.HTTP_DEFAULT),
        retry_max_attempts=retry_cfg.max_retries,
        retry_backoff=retry_cfg.backoff,
    )


def current_qrcode_login_app() -> str:
    """Return the configured default app binding for Cloud115 QR login."""
    s = get_settings()
    return str(getattr(s, "CLOUD115_QR_APP", "alipaymini") or "alipaymini").strip() or "alipaymini"


async def start_qrcode_login(app: Optional[str] = None) -> Dict[str, Any]:
    """Start 115 QR login using the configured app binding."""
    _configure_login_runtime()
    app_name = str(app or current_qrcode_login_app() or "alipaymini").strip() or "alipaymini"
    return await _start_qrcode_login(app=app_name)


async def poll_qrcode_status(uid: str) -> Dict[str, Any]:
    """Poll 115 QR login status using the canonical login module."""
    _configure_login_runtime()
    return await _poll_qrcode_status(uid)


async def exchange_qrcode_for_cookie(uid: str) -> str:
    """Exchange a confirmed QR session for cookie using the canonical login module."""
    _configure_login_runtime()
    return await _exchange_qrcode_for_cookie(uid)


__all__ = ["current_qrcode_login_app", "start_qrcode_login", "poll_qrcode_status", "exchange_qrcode_for_cookie"]
