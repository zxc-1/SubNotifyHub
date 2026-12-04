"""TG webhook 的 secret_token：setWebhook 时带上，入站校验 X-Telegram-Bot-Api-Secret-Token。

值由 TG_BOT_TOKEN 和 TG_BOT_WEBHOOK_SECRET 推出来（HMAC-SHA256 hex），不新增配置；
只拿到 webhook URL（路径里的 secret）推不出请求头，伪造不了 update。
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import logging
import re
from types import SimpleNamespace
from typing import Any

import pytest

from api import tg_bot as tg_bot_api
from application.errors import AppError
from core.logging import bizlog
from tg_bot.infra import webhook_setup

_BOT_TOKEN = "123456:unit-bot-token"
_PATH_SECRET = "unit-path-secret"
_HEADER = "X-Telegram-Bot-Api-Secret-Token"


def _expected_header(bot_token: str = _BOT_TOKEN, path_secret: str = _PATH_SECRET) -> str:
    return hmac.new(bot_token.encode(), path_secret.encode(), hashlib.sha256).hexdigest()


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _capture(name: str):
    handler = _Capture()
    base = logging.getLogger(name)
    old_level, old_propagate = base.level, base.propagate
    base.addHandler(handler)
    base.setLevel(logging.DEBUG)
    base.propagate = False
    try:
        yield handler.records
    finally:
        base.removeHandler(handler)
        base.setLevel(old_level)
        base.propagate = old_propagate


def _setup_settings(**overrides: Any) -> SimpleNamespace:
    values: dict[str, Any] = {
        "TG_BOT_MODE": "webhook",
        "TG_BOT_INBOUND_ENABLED": True,
        "TG_BOT_TOKEN": _BOT_TOKEN,
        "TG_BOT_WEBHOOK_URL": "",
        "TG_BOT_WEBHOOK_BASE_URL": "https://bot.example.test",
        "TG_BOT_WEBHOOK_SECRET": _PATH_SECRET,
        "TG_BOT_WEBHOOK_DROP_PENDING_UPDATES": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


async def _registered_payloads(monkeypatch: pytest.MonkeyPatch, settings: SimpleNamespace) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []

    async def _fake_tg_call_json(method: str, **kwargs: Any) -> dict[str, Any]:
        assert method == "setWebhook"
        payloads.append(dict(kwargs.get("json_payload") or {}))
        return {"ok": True}

    monkeypatch.setattr(webhook_setup, "get_settings", lambda: settings)
    monkeypatch.setattr(webhook_setup, "tg_call_json", _fake_tg_call_json)
    await webhook_setup.ensure_webhook()
    return payloads


@pytest.mark.asyncio
async def test_set_webhook_registers_derived_secret_token(monkeypatch: pytest.MonkeyPatch) -> None:
    payloads = await _registered_payloads(monkeypatch, _setup_settings())

    assert payloads == [{"url": f"https://bot.example.test/tg/webhook/{_PATH_SECRET}", "secret_token": _expected_header()}]
    # Telegram 只接受 1-256 位的 A-Z a-z 0-9 _ -
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,256}", payloads[0]["secret_token"])


@pytest.mark.asyncio
async def test_secret_token_changes_with_either_input(monkeypatch: pytest.MonkeyPatch) -> None:
    base = (await _registered_payloads(monkeypatch, _setup_settings()))[0]["secret_token"]
    other_bot = (await _registered_payloads(monkeypatch, _setup_settings(TG_BOT_TOKEN="654321:other")))[0]["secret_token"]
    other_path = (await _registered_payloads(monkeypatch, _setup_settings(TG_BOT_WEBHOOK_SECRET="other-path")))[0]["secret_token"]

    assert len({base, other_bot, other_path}) == 3


@pytest.mark.asyncio
async def test_explicit_url_without_path_secret_sends_no_secret_token(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _setup_settings(TG_BOT_WEBHOOK_URL="https://bot.example.test/hook", TG_BOT_WEBHOOK_SECRET="")

    assert await _registered_payloads(monkeypatch, settings) == [{"url": "https://bot.example.test/hook"}]


@pytest.mark.asyncio
async def test_secret_token_never_reaches_setup_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    with _capture("tg_bot.infra.webhook_setup") as records:
        await _registered_payloads(monkeypatch, _setup_settings())

    assert records
    assert all(_expected_header() not in f"{record.getMessage()} {vars(record)!r}" for record in records)


class _InboundRequest:
    client = SimpleNamespace(host="127.0.0.1")

    def __init__(self, headers: dict[str, str] | None = None) -> None:
        self.headers = headers or {}

    async def json(self) -> dict[str, Any]:
        return {"update_id": 9}


def _inbound_settings(**overrides: Any) -> SimpleNamespace:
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
def processed(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    seen: list[object] = []

    async def _process_update(payload: object) -> None:
        seen.append(payload)

    monkeypatch.setattr(tg_bot_api, "process_update", _process_update)
    return seen


@pytest.mark.asyncio
async def test_inbound_with_matching_header_is_processed(monkeypatch: pytest.MonkeyPatch, processed: list[object]) -> None:
    monkeypatch.setattr(tg_bot_api, "get_settings", lambda: _inbound_settings())

    response = await tg_bot_api.tg_webhook(_PATH_SECRET, _InboundRequest({_HEADER: _expected_header()}))  # type: ignore[arg-type]

    assert response.status_code == 200
    assert processed == [{"update_id": 9}]


@pytest.mark.asyncio
@pytest.mark.parametrize("headers", [{}, {_HEADER: ""}, {_HEADER: "forged"}, {_HEADER: _PATH_SECRET}, {_HEADER: _expected_header()[:-1]}])
async def test_inbound_without_matching_header_is_403(monkeypatch: pytest.MonkeyPatch, processed: list[object], headers: dict[str, str]) -> None:
    monkeypatch.setattr(tg_bot_api, "get_settings", lambda: _inbound_settings())

    with pytest.raises(AppError) as exc_info:
        await tg_bot_api.tg_webhook(_PATH_SECRET, _InboundRequest(headers))  # type: ignore[arg-type]

    assert exc_info.value.status_code == 403
    assert processed == []


@pytest.mark.asyncio
@pytest.mark.parametrize("bot_token", [None, ""])
async def test_inbound_without_bot_token_fails_closed(monkeypatch: pytest.MonkeyPatch, processed: list[object], bot_token: object) -> None:
    monkeypatch.setattr(tg_bot_api, "get_settings", lambda: _inbound_settings(TG_BOT_TOKEN=bot_token))

    with pytest.raises(AppError) as exc_info:
        await tg_bot_api.tg_webhook(_PATH_SECRET, _InboundRequest({_HEADER: _expected_header()}))  # type: ignore[arg-type]

    assert exc_info.value.status_code == 403
    assert processed == []


@pytest.mark.asyncio
async def test_wrong_path_secret_is_still_404_even_with_valid_header(monkeypatch: pytest.MonkeyPatch, processed: list[object]) -> None:
    monkeypatch.setattr(tg_bot_api, "get_settings", lambda: _inbound_settings())

    with pytest.raises(AppError) as exc_info:
        await tg_bot_api.tg_webhook("wrong-path", _InboundRequest({_HEADER: _expected_header()}))  # type: ignore[arg-type]

    assert exc_info.value.status_code == 404
    assert processed == []


@pytest.mark.asyncio
async def test_rejected_header_is_logged_with_next_step_but_without_secret(monkeypatch: pytest.MonkeyPatch, processed: list[object]) -> None:
    monkeypatch.setattr(tg_bot_api, "get_settings", lambda: _inbound_settings())
    # 告警按 reason 限频；清空限频表，避免前面的用例把这一条压掉。
    monkeypatch.setattr(bizlog, "_throttle_map", {})

    with _capture("api.tg_bot") as records:
        for _ in range(3):
            with pytest.raises(AppError):
                await tg_bot_api.tg_webhook(_PATH_SECRET, _InboundRequest({_HEADER: "forged"}))  # type: ignore[arg-type]

    warnings = [r for r in records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    text = f"{warnings[0].getMessage()} {vars(warnings[0])!r}"
    assert "建议" in text
    assert _expected_header() not in text
    assert _PATH_SECRET not in text
