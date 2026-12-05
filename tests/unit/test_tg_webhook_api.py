from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from api import tg_bot as tg_bot_api
from application.errors import AppError
from core.exceptions.base import ValidationError as AppValidationError
from core.webhook_security import tg_webhook_secret_token

# 入站要带 setWebhook 时登记的 secret_token（由 TG_BOT_TOKEN 和路径 secret 推出）。
_TG_BOT_TOKEN = "42:unit-bot-token"
_TG_HEADERS = {"X-Telegram-Bot-Api-Secret-Token": tg_webhook_secret_token(_TG_BOT_TOKEN, "secret-1")}


@pytest.mark.asyncio
async def test_tg_webhook_ok_on_error_does_not_claim_processed_success(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fail_process_update(_payload):  # type: ignore[no-untyped-def]
        raise RuntimeError("boom")

    class _Request:
        client = SimpleNamespace(host="127.0.0.1")
        headers = _TG_HEADERS

        async def json(self):
            return {"update_id": 123}

    monkeypatch.setattr(
        tg_bot_api,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED=True,
            TG_BOT_MODE="webhook",
            TG_BOT_TOKEN=_TG_BOT_TOKEN,
            TG_BOT_WEBHOOK_SECRET="secret-1",
            TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR=True,
        ),
    )
    monkeypatch.setattr(tg_bot_api, "process_update", _fail_process_update)

    response = await tg_bot_api.tg_webhook("secret-1", _Request())

    assert response.status_code == 200
    body = json.loads(response.body.decode("utf-8"))
    assert body["success"] is True
    assert body["data"]["processed"] is False
    assert body["data"]["acknowledged"] is True


@pytest.mark.asyncio
async def test_tg_webhook_rejects_non_object_json_without_processing_update(monkeypatch: pytest.MonkeyPatch) -> None:
    processed: list[object] = []

    async def _process_update(payload):  # type: ignore[no-untyped-def]
        processed.append(payload)

    class _Request:
        client = SimpleNamespace(host="127.0.0.1")
        headers = _TG_HEADERS

        async def json(self):
            return ["not", "object"]

    monkeypatch.setattr(
        tg_bot_api,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED=True,
            TG_BOT_MODE="webhook",
            TG_BOT_TOKEN=_TG_BOT_TOKEN,
            TG_BOT_WEBHOOK_SECRET="secret-1",
            TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR=True,
        ),
    )
    monkeypatch.setattr(tg_bot_api, "process_update", _process_update)

    with pytest.raises(AppValidationError) as exc:
        await tg_bot_api.tg_webhook("secret-1", _Request())

    assert exc.value.status_code == 400
    assert exc.value.error_code == tg_bot_api.ErrorCodes.VALIDATION_ERROR
    assert processed == []


@pytest.mark.asyncio
async def test_tg_webhook_rejects_string_false_inbound_without_processing_update(monkeypatch: pytest.MonkeyPatch) -> None:
    processed: list[object] = []

    async def _process_update(payload):  # type: ignore[no-untyped-def]
        processed.append(payload)

    class _Request:
        client = SimpleNamespace(host="127.0.0.1")
        headers = _TG_HEADERS

        async def json(self):
            return {"update_id": 123}

    monkeypatch.setattr(
        tg_bot_api,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED="false",
            TG_BOT_MODE="webhook",
            TG_BOT_TOKEN=_TG_BOT_TOKEN,
            TG_BOT_WEBHOOK_SECRET="secret-1",
            TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR=True,
        ),
    )
    monkeypatch.setattr(tg_bot_api, "process_update", _process_update)

    with pytest.raises(AppError) as exc:
        await tg_bot_api.tg_webhook("secret-1", _Request())

    assert exc.value.status_code == 404
    assert exc.value.error_code == tg_bot_api.ErrorCodes.DISABLED
    assert processed == []


@pytest.mark.asyncio
async def test_tg_webhook_respects_string_false_return_ok_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fail_process_update(_payload):  # type: ignore[no-untyped-def]
        raise RuntimeError("boom")

    class _Request:
        client = SimpleNamespace(host="127.0.0.1")
        headers = _TG_HEADERS

        async def json(self):
            return {"update_id": 123}

    monkeypatch.setattr(
        tg_bot_api,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED=True,
            TG_BOT_MODE="webhook",
            TG_BOT_TOKEN=_TG_BOT_TOKEN,
            TG_BOT_WEBHOOK_SECRET="secret-1",
            TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR="false",
        ),
    )
    monkeypatch.setattr(tg_bot_api, "process_update", _fail_process_update)

    with pytest.raises(AppError) as exc:
        await tg_bot_api.tg_webhook("secret-1", _Request())

    assert exc.value.status_code == 500
    assert exc.value.error_code == tg_bot_api.ErrorCodes.INTERNAL_ERROR
