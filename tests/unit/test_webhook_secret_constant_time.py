"""密钥比较必须走常量时间（hmac.compare_digest），外部放行/拒绝行为保持不变。"""

from __future__ import annotations

import hmac
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from api import tg_bot as tg_bot_api
from application.errors import AppError
from core import webhook_security
from forward_bridge import config as forward_config


def _text(value: object) -> str:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "surrogatepass")
    return str(value)


@pytest.fixture
def digest_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """记录每次 hmac.compare_digest 的入参（仍委托真实实现）。"""
    calls: list[tuple[str, str]] = []
    real = hmac.compare_digest

    def _spy(a, b):  # type: ignore[no-untyped-def]
        calls.append((_text(a), _text(b)))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", _spy)
    return calls


def _compared(calls: list[tuple[str, str]], provided: str, expected: str) -> bool:
    return any(sorted(pair) == sorted((provided, expected)) for pair in calls)


@pytest.mark.parametrize(
    ("provided", "expected", "result"),
    [
        ("s3cret-token", "s3cret-token", True),
        ("s3cret-tokeX", "s3cret-token", False),
        ("short", "s3cret-token", False),
    ],
)
def test_secret_matches_uses_compare_digest(digest_calls, provided: str, expected: str, result: bool) -> None:
    assert webhook_security.secret_matches(provided, expected) is result
    assert _compared(digest_calls, provided, expected)


@pytest.mark.parametrize(("provided", "expected"), [(None, "s3cret"), ("", "s3cret"), ("s3cret", ""), ("s3cret", None), (None, None), ("", "")])
def test_secret_matches_fails_closed_on_missing_values(provided: object, expected: object) -> None:
    assert webhook_security.secret_matches(provided, expected) is False


def test_secret_matches_handles_non_ascii_without_raising() -> None:
    assert webhook_security.secret_matches("密钥-1", "密钥-1") is True
    assert webhook_security.secret_matches("密钥-2", "密钥-1") is False
    assert webhook_security.secret_matches("\udcff", "s3cret") is False


def _emby_settings(**overrides: object) -> SimpleNamespace:
    values = {
        "WEBHOOK_TRUST_PROXY_HEADERS": False,
        "WEBHOOK_TRUSTED_PROXY_IPS": [],
        "WEBHOOK_ALLOWED_IPS": [],
        "WEBHOOK_SECRET": "emby-secret",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _plain_request(*, headers: dict[str, str] | None = None, query: dict[str, str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers=headers or {}, query_params=query or {})


def test_emby_webhook_token_compared_in_constant_time(monkeypatch: pytest.MonkeyPatch, digest_calls) -> None:
    monkeypatch.setattr(webhook_security, "get_settings", lambda: _emby_settings())

    webhook_security.verify_emby_webhook(_plain_request(query={"token": "emby-secret"}))
    assert _compared(digest_calls, "emby-secret", "emby-secret")

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_emby_webhook(_plain_request(query={"token": "emby-secreX"}))
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "INVALID_TOKEN"
    assert _compared(digest_calls, "emby-secreX", "emby-secret")


def test_emby_webhook_non_ascii_wrong_token_still_403(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(webhook_security, "get_settings", lambda: _emby_settings())

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_emby_webhook(_plain_request(query={"token": "错误口令"}))
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "INVALID_TOKEN"


def _mediahelp_settings() -> SimpleNamespace:
    return SimpleNamespace(MEDIAHELP_TOKEN="mh-secret", WEBHOOK_TRUST_PROXY_HEADERS=False)


def test_mediahelp_notify_token_compared_in_constant_time(monkeypatch: pytest.MonkeyPatch, digest_calls) -> None:
    monkeypatch.setattr(webhook_security, "get_settings", _mediahelp_settings)

    webhook_security.verify_mediahelp_notify(_plain_request(headers={"X-MediaHelp-Token": "mh-secret"}), None)
    assert _compared(digest_calls, "mh-secret", "mh-secret")

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_mediahelp_notify(_plain_request(headers={"Authorization": "Bearer mh-secreX"}), None)
    assert exc_info.value.status_code == 401
    assert _compared(digest_calls, "mh-secreX", "mh-secret")


def test_mediahelp_notify_missing_token_still_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(webhook_security, "get_settings", _mediahelp_settings)

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_mediahelp_notify(_plain_request(), None)
    assert exc_info.value.status_code == 401


_TG_BOT_TOKEN = "42:tg-bot-token"
_TG_HEADER_VALUE = webhook_security.tg_webhook_secret_token(_TG_BOT_TOKEN, "tg-secret")


class _TgRequest:
    client = SimpleNamespace(host="127.0.0.1")
    headers = {"X-Telegram-Bot-Api-Secret-Token": _TG_HEADER_VALUE}

    async def json(self):
        return {"update_id": 7}


def _tg_settings(secret: object = "tg-secret") -> SimpleNamespace:
    return SimpleNamespace(
        TG_BOT_INBOUND_ENABLED=True,
        TG_BOT_MODE="webhook",
        TG_BOT_TOKEN=_TG_BOT_TOKEN,
        TG_BOT_WEBHOOK_SECRET=secret,
        TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR=True,
    )


@pytest.mark.asyncio
async def test_tg_webhook_secret_compared_in_constant_time(monkeypatch: pytest.MonkeyPatch, digest_calls) -> None:
    processed: list[object] = []

    async def _process_update(payload):  # type: ignore[no-untyped-def]
        processed.append(payload)

    monkeypatch.setattr(tg_bot_api, "get_settings", lambda: _tg_settings())
    monkeypatch.setattr(tg_bot_api, "process_update", _process_update)

    response = await tg_bot_api.tg_webhook("tg-secret", _TgRequest())  # type: ignore[arg-type]
    assert response.status_code == 200
    assert processed == [{"update_id": 7}]
    assert _compared(digest_calls, "tg-secret", "tg-secret")
    assert _compared(digest_calls, _TG_HEADER_VALUE, _TG_HEADER_VALUE)

    with pytest.raises(AppError) as exc_info:
        await tg_bot_api.tg_webhook("tg-secreX", _TgRequest())  # type: ignore[arg-type]
    assert exc_info.value.status_code == 404
    assert _compared(digest_calls, "tg-secreX", "tg-secret")
    assert processed == [{"update_id": 7}]


@pytest.mark.asyncio
@pytest.mark.parametrize("configured", ["", None])
async def test_tg_webhook_rejects_when_secret_not_configured(monkeypatch: pytest.MonkeyPatch, configured: object) -> None:
    async def _unexpected(_payload):  # type: ignore[no-untyped-def]
        raise AssertionError("未配置 secret 时不应处理 update")

    monkeypatch.setattr(tg_bot_api, "get_settings", lambda: _tg_settings(configured))
    monkeypatch.setattr(tg_bot_api, "process_update", _unexpected)

    with pytest.raises(AppError) as exc_info:
        await tg_bot_api.tg_webhook("", _TgRequest())  # type: ignore[arg-type]
    assert exc_info.value.status_code == 404


def _forward_request() -> Request:
    return Request(
        {"type": "http", "method": "GET", "path": "/forward/api/v1/subscribe/user/u", "headers": [], "query_string": b"", "client": ("127.0.0.1", 1)}
    )


@pytest.mark.asyncio
async def test_forward_token_compared_in_constant_time(monkeypatch: pytest.MonkeyPatch, digest_calls) -> None:
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: SimpleNamespace(FORWARD_BRIDGE_TOKEN="fw-secret"))

    await forward_config.verify_forward_token(_forward_request(), "fw-secret")
    assert _compared(digest_calls, "fw-secret", "fw-secret")

    with pytest.raises(HTTPException) as exc_info:
        await forward_config.verify_forward_token(_forward_request(), "fw-secreX")
    assert exc_info.value.status_code == 401
    assert _compared(digest_calls, "fw-secreX", "fw-secret")


@pytest.mark.asyncio
@pytest.mark.parametrize("provided", [None, ""])
async def test_forward_token_missing_header_still_401(monkeypatch: pytest.MonkeyPatch, provided: object) -> None:
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: SimpleNamespace(FORWARD_BRIDGE_TOKEN="fw-secret"))

    with pytest.raises(HTTPException) as exc_info:
        await forward_config.verify_forward_token(_forward_request(), provided)  # type: ignore[arg-type]
    assert exc_info.value.status_code == 401
