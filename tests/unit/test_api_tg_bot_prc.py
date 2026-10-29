from __future__ import annotations

from types import SimpleNamespace

import pytest

import api.tg_bot as tg_bot_api
from application.errors import AppError
from core.webhook_security import tg_webhook_secret_token

# 入站要带 setWebhook 时登记的 secret_token（由 TG_BOT_TOKEN 和路径 secret 推出）。
_TG_BOT_TOKEN = "42:unit-bot-token"
_TG_HEADERS = {"X-Telegram-Bot-Api-Secret-Token": tg_webhook_secret_token(_TG_BOT_TOKEN, "secret")}


class _Request:
    client = SimpleNamespace(host="127.0.0.1")
    headers = _TG_HEADERS

    async def json(self):
        return {"update_id": 1}


@pytest.mark.asyncio
async def test_tg_webhook_treats_false_string_return_ok_on_error_as_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        tg_bot_api,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED=True,
            TG_BOT_MODE="webhook",
            TG_BOT_TOKEN=_TG_BOT_TOKEN,
            TG_BOT_WEBHOOK_SECRET="secret",
            TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR="false",
        ),
    )

    async def _boom(_payload):
        raise RuntimeError("dispatch failed")

    monkeypatch.setattr(tg_bot_api, "process_update", _boom)

    with pytest.raises(AppError) as exc_info:
        await tg_bot_api.tg_webhook("secret", _Request())  # type: ignore[arg-type]

    assert exc_info.value.status_code == 500


@pytest.mark.asyncio
async def test_tg_webhook_treats_false_string_inbound_flag_as_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        tg_bot_api,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED="false",
            TG_BOT_MODE="webhook",
            TG_BOT_TOKEN=_TG_BOT_TOKEN,
            TG_BOT_WEBHOOK_SECRET="secret",
            TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR=True,
        ),
    )

    async def _unexpected_process_update(_payload):
        raise AssertionError("disabled inbound flag should reject before dispatch")

    monkeypatch.setattr(tg_bot_api, "process_update", _unexpected_process_update)

    with pytest.raises(AppError) as exc_info:
        await tg_bot_api.tg_webhook("secret", _Request())  # type: ignore[arg-type]

    assert exc_info.value.status_code == 404
