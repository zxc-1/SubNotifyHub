from __future__ import annotations

from types import SimpleNamespace

from integrations import telegram_runtime


def test_default_telegram_runtime_builder_uses_settings_url(monkeypatch) -> None:
    monkeypatch.setattr(telegram_runtime, "get_settings", lambda: SimpleNamespace(URL_TELEGRAM_API="https://tg.proxy.local"))
    telegram_runtime.configure_telegram_runtime(build_api_url=None)

    try:
        assert telegram_runtime.build_telegram_api_url("token", "sendMessage") == "https://tg.proxy.local/bottoken/sendMessage"
    finally:
        telegram_runtime.configure_telegram_runtime(build_api_url=None)
