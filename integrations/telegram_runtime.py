from __future__ import annotations

from typing import Callable

from core.logging import get_biz_logger
from ports.settings_provider import get_settings

TelegramApiUrlBuilder = Callable[[str, str], str]

_DEFAULT_TELEGRAM_API_BASE = "https://api.telegram.org"

biz = get_biz_logger(__name__)


def _default_api_url_builder(token: str, method: str) -> str:
    try:
        base = str(getattr(get_settings(), "URL_TELEGRAM_API", _DEFAULT_TELEGRAM_API_BASE) or _DEFAULT_TELEGRAM_API_BASE).rstrip("/")
    except Exception as e:
        biz.warn_once(
            "⚠️ 读取 Telegram API URL 配置失败（回退到默认 Telegram API）。建议：请检查 URL_TELEGRAM_API 配置与 settings_provider 注入状态。",
            key="telegram_runtime_api_url_config_failed",
            exc=e,
        )
        base = _DEFAULT_TELEGRAM_API_BASE

    return f"{base}/bot{token}/{method}"


_api_url_builder: TelegramApiUrlBuilder = _default_api_url_builder


def configure_telegram_runtime(*, build_api_url: TelegramApiUrlBuilder | None = None) -> None:
    global _api_url_builder
    _api_url_builder = build_api_url or _default_api_url_builder


def build_telegram_api_url(token: str, method: str) -> str:
    return _api_url_builder(str(token or ""), str(method or ""))
