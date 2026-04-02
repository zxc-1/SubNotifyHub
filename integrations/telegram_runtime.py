from __future__ import annotations

from typing import Callable

TelegramApiUrlBuilder = Callable[[str, str], str]


def _default_api_url_builder(token: str, method: str) -> str:
    return f"https://api.telegram.org/bot{token}/{method}"


_api_url_builder: TelegramApiUrlBuilder = _default_api_url_builder


def configure_telegram_runtime(*, build_api_url: TelegramApiUrlBuilder | None = None) -> None:
    global _api_url_builder
    _api_url_builder = build_api_url or _default_api_url_builder


def build_telegram_api_url(token: str, method: str) -> str:
    return _api_url_builder(str(token or ""), str(method or ""))
