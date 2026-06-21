from __future__ import annotations

import importlib
from typing import Any

import pytest


def test_telegram_transport_stage_modules_exist() -> None:
    from tg_bot.infra import (
        telegram_audit_ops,
        telegram_edit_ops,
        telegram_media_ops,
        telegram_retry_ops,
        telegram_send_ops,
    )

    assert callable(getattr(telegram_audit_ops, "tg_audit_max_len", None))
    assert callable(getattr(telegram_audit_ops, "tg_audit_hash", None))
    assert callable(getattr(telegram_retry_ops, "tg_call_json_ordered", None))
    assert callable(getattr(telegram_retry_ops, "tg_get_updates", None))
    assert callable(getattr(telegram_send_ops, "tg_send_message_ret", None))
    assert callable(getattr(telegram_send_ops, "tg_send_message", None))
    assert callable(getattr(telegram_send_ops, "tg_answer_callback", None))
    assert callable(getattr(telegram_send_ops, "tg_send_message_with_token", None))
    assert callable(getattr(telegram_media_ops, "tg_send_photo_ret", None))
    assert callable(getattr(telegram_edit_ops, "tg_edit_message", None))
    assert callable(getattr(telegram_edit_ops, "tg_edit_message_kb", None))
    assert callable(getattr(telegram_edit_ops, "tg_edit_message_caption_kb", None))
    assert callable(getattr(telegram_edit_ops, "tg_clear_keyboard", None))


def test_telegram_api_audit_wrapper_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_api, telegram_audit_ops

    monkeypatch.setattr(telegram_audit_ops, "tg_audit_hash", lambda text: f"hash:{text}")  # type: ignore[no-untyped-def]

    assert telegram_api._tg_audit_hash("demo") == "hash:demo"


@pytest.mark.asyncio
async def test_telegram_api_retry_wrapper_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_api, telegram_retry_ops

    seen: dict[str, Any] = {}
    marker = {"ok": True}

    async def _fake_retry(*args: Any, **kwargs: Any) -> dict[str, Any]:
        seen["args"] = args
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(telegram_retry_ops, "tg_call_json_ordered", _fake_retry)

    result = await telegram_api._tg_call_json_ordered(42, "sendMessage", json_payload={"text": "x"})

    assert result is marker
    assert seen["args"][:2] == (42, "sendMessage")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("module_name", "func_name", "args", "kwargs"),
    [
        ("telegram_send_ops", "tg_send_message_ret", (42, "hello"), {}),
        ("telegram_send_ops", "tg_send_message_with_token", (42, "hello"), {"token": "t"}),
        ("telegram_send_ops", "tg_send_message", (42, "hello"), {}),
        ("telegram_send_ops", "tg_answer_callback", ("cb-1", "hello"), {}),
        ("telegram_media_ops", "tg_send_photo_ret", (42, b"png"), {"caption": "hello"}),
        ("telegram_edit_ops", "tg_edit_message", (42, 9, "hello"), {}),
        ("telegram_edit_ops", "tg_edit_message_kb", (42, 9, "hello"), {"reply_markup": {"inline_keyboard": []}}),
        ("telegram_edit_ops", "tg_edit_message_caption_kb", (42, 9, "hello"), {"reply_markup": {"inline_keyboard": []}}),
        ("telegram_edit_ops", "tg_clear_keyboard", (42, 9), {}),
    ],
)
async def test_telegram_api_public_wrappers_delegate(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    func_name: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> None:
    telegram_api = importlib.import_module("tg_bot.infra.telegram_api")
    target_module = importlib.import_module(f"tg_bot.infra.{module_name}")
    seen: dict[str, Any] = {}
    marker = object()

    async def _fake_impl(*call_args: Any, **call_kwargs: Any) -> object:
        seen["args"] = call_args
        seen["kwargs"] = call_kwargs
        return marker

    monkeypatch.setattr(target_module, func_name, _fake_impl)

    result = await getattr(telegram_api, func_name)(*args, **kwargs)

    assert result is marker
    assert seen["args"] == args
    assert seen["kwargs"] == kwargs


@pytest.mark.asyncio
async def test_telegram_bot_api_adapter_get_updates_passes_resolved_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_api_adapter

    seen: dict[str, Any] = {}

    async def _fake_get_updates(
        token: str,
        *,
        offset: int | None = None,
        timeout: int | None = None,
        allowed_updates: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        seen["token"] = token
        seen["offset"] = offset
        seen["timeout"] = timeout
        seen["allowed_updates"] = allowed_updates
        return [{"update_id": 1}]

    monkeypatch.setattr(telegram_api_adapter, "_resolve_token", lambda _token=None: "resolved-token", raising=False)
    monkeypatch.setattr(telegram_api_adapter, "tg_get_updates", _fake_get_updates)

    result = await telegram_api_adapter.TelegramBotApiAdapter().get_updates(offset=7, timeout=11, allowed_updates=["message"])

    assert result == [{"update_id": 1}]
    assert seen == {
        "token": "resolved-token",
        "offset": 7,
        "timeout": 11,
        "allowed_updates": ["message"],
    }


@pytest.mark.asyncio
async def test_telegram_bot_api_adapter_get_updates_uses_safe_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_api_adapter

    seen: dict[str, Any] = {}

    async def _fake_get_updates(
        token: str,
        *,
        offset: int,
        timeout: int,
        allowed_updates: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        seen["token"] = token
        seen["offset"] = offset
        seen["timeout"] = timeout
        seen["allowed_updates"] = allowed_updates
        return []

    monkeypatch.setattr(telegram_api_adapter, "_resolve_token", lambda _token=None: "resolved-token", raising=False)
    monkeypatch.setattr(telegram_api_adapter, "tg_get_updates", _fake_get_updates)

    result = await telegram_api_adapter.TelegramBotApiAdapter().get_updates()

    assert result == []
    assert seen == {
        "token": "resolved-token",
        "offset": 0,
        "timeout": 25,
        "allowed_updates": None,
    }
