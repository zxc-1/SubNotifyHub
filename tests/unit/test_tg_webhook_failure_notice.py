"""Webhook 处理 update 出错时，和轮询一样写失败表并回用户一句「处理失败」。

以前 webhook 只记日志、回 200，用户发了消息什么都收不到；轮询早就会写失败表并提示。
提示放在响应发出之后（BackgroundTask）：Telegram 等 webhook 响应有超时，超时会重投同一个 update，
重投会把前面已经做了一半的事再做一遍。
配置成出错返回 500 时 Telegram 会自己重投，这时不记也不提示，免得每次重投都刷一条。
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import tg_bot as tg_bot_api
from application.errors import AppError
from bootstrap import request_logging
from core.middleware.response_envelope import add_response_envelope_middleware
from core.webhook_security import tg_webhook_secret_token
from tg_bot.infra import polling

_BOT_TOKEN = "42:unit-bot-token"
_PATH_SECRET = "secret-1"
_HEADERS = {"X-Telegram-Bot-Api-Secret-Token": tg_webhook_secret_token(_BOT_TOKEN, _PATH_SECRET)}
_UPDATE = {"update_id": 123, "message": {"chat": {"id": 456}, "text": "hi"}}
_GENERIC_NOTICE = "❌ 处理失败：内部错误（已记录日志）。\n建议：请稍后重试；如需排查请联系管理员并提供发生时间与截图。"


class _Request:
    client = SimpleNamespace(host="127.0.0.1")
    headers = _HEADERS

    async def json(self) -> dict[str, Any]:
        return dict(_UPDATE)


def _settings(**overrides: Any) -> SimpleNamespace:
    values: dict[str, Any] = {
        "TG_BOT_INBOUND_ENABLED": True,
        "TG_BOT_MODE": "webhook",
        "TG_BOT_TOKEN": _BOT_TOKEN,
        "TG_BOT_WEBHOOK_SECRET": _PATH_SECRET,
        "TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture
def failing_update(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(_payload: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(tg_bot_api, "process_update", _boom)


@pytest.fixture
def side_effects(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """只替换写库和发消息这两个外部副作用，记录 + 提示的流程本身走真的。"""
    seen: dict[str, list[Any]] = {"recorded": [], "sent": []}

    def _record(update_id: int, chat_id: int | None, *, error: str, payload: dict, trace: str) -> None:
        seen["recorded"].append({"update_id": update_id, "chat_id": chat_id, "error": error, "payload": payload, "trace": trace})

    async def _send(chat_id: int, text: str, *, token: str) -> None:
        seen["sent"].append((chat_id, text, token))

    monkeypatch.setattr(polling, "_tgdb_init", lambda: None)
    monkeypatch.setattr(polling, "_record_failed_update", _record)
    monkeypatch.setattr(polling, "tg_send_message_with_token", _send)
    return seen


@pytest.mark.asyncio
@pytest.mark.usefixtures("failing_update")
async def test_failed_update_is_recorded_and_user_told_after_the_response(monkeypatch: pytest.MonkeyPatch, side_effects: dict[str, list[Any]]) -> None:
    monkeypatch.setattr(tg_bot_api, "get_settings", lambda: _settings())

    response = await tg_bot_api.tg_webhook(_PATH_SECRET, _Request())  # type: ignore[arg-type]

    assert response.status_code == 200
    body = json.loads(bytes(response.body).decode("utf-8"))
    assert body["data"] == {"processed": False, "acknowledged": True, "error": "process_update_failed"}
    assert response.background is not None, "处理失败要在响应之后补记失败表、提示用户"
    # 响应发出前什么都还没做：提示不能拖慢给 Telegram 的响应
    assert side_effects == {"recorded": [], "sent": []}

    await response.background()

    assert side_effects["sent"] == [(456, _GENERIC_NOTICE, _BOT_TOKEN)]
    [record] = side_effects["recorded"]
    assert (record["update_id"], record["chat_id"], record["error"]) == (123, 456, "RuntimeError: boom")
    assert record["payload"] == _UPDATE
    # 堆栈要在 except 里取，取晚了只剩 NoneType: None
    assert "Traceback" in record["trace"] and "RuntimeError: boom" in record["trace"]


@pytest.mark.asyncio
@pytest.mark.usefixtures("failing_update")
async def test_retry_mode_neither_records_nor_notifies(monkeypatch: pytest.MonkeyPatch, side_effects: dict[str, list[Any]]) -> None:
    monkeypatch.setattr(tg_bot_api, "get_settings", lambda: _settings(TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR=False))

    with pytest.raises(AppError) as exc_info:
        await tg_bot_api.tg_webhook(_PATH_SECRET, _Request())  # type: ignore[arg-type]

    assert exc_info.value.status_code == 500
    assert side_effects == {"recorded": [], "sent": []}


@pytest.mark.usefixtures("failing_update")
def test_notice_survives_the_real_middleware_stack(monkeypatch: pytest.MonkeyPatch, side_effects: dict[str, list[Any]]) -> None:
    monkeypatch.setattr(tg_bot_api, "get_settings", lambda: _settings())
    app = FastAPI()
    app.include_router(tg_bot_api.router)
    add_response_envelope_middleware(app)
    request_logging.add_request_logging_middleware(app=app)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(f"/tg/webhook/{_PATH_SECRET}", json=_UPDATE, headers=_HEADERS)

    assert response.status_code == 200
    assert response.json()["data"]["processed"] is False
    assert side_effects["sent"] == [(456, _GENERIC_NOTICE, _BOT_TOKEN)]
    assert [r["update_id"] for r in side_effects["recorded"]] == [123]
