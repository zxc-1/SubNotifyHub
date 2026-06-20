from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


class _Log:
    def warn(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def run(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def ok(self, *_args: Any, **_kwargs: Any) -> None:
        return None


@pytest.mark.asyncio
async def test_apply_runtime_settings_registers_webhook_on_webhook_mode_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.runtime import usecases
    from tg_bot.infra import webhook_setup

    polling_calls: list[list[str]] = []
    webhook_calls: list[str] = []

    async def _apply_tg_polling(_app: Any, changed_keys: list[str], *, log: Any = None) -> None:
        polling_calls.append(list(changed_keys))

    async def _ensure_webhook() -> None:
        webhook_calls.append("ensure_webhook")

    monkeypatch.setattr(
        usecases,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_MODE="webhook",
            TG_BOT_INBOUND_ENABLED=True,
            TG_BOT_TOKEN="token-1",
            TG_BOT_WEBHOOK_URL="https://example.test/tg/webhook/secret",
        ),
    )
    monkeypatch.setattr(usecases, "build_base_notifier", lambda _settings: object())
    monkeypatch.setattr(usecases, "HookedNotifier", lambda _base, _on_sent: object())
    monkeypatch.setattr(usecases, "build_notifier", lambda _settings, *, downstream, task_registry: object())
    monkeypatch.setattr(usecases, "apply_tg_polling", _apply_tg_polling)
    monkeypatch.setattr(webhook_setup, "ensure_webhook", _ensure_webhook)

    await usecases.apply_runtime_settings(SimpleNamespace(state=SimpleNamespace()), ["TG_BOT_MODE"], log=_Log())

    assert polling_calls == [["TG_BOT_MODE"]]
    assert webhook_calls == ["ensure_webhook"]


@pytest.mark.asyncio
async def test_apply_runtime_settings_deletes_webhook_when_inbound_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.runtime import usecases
    from tg_bot.infra import webhook_setup

    polling_calls: list[list[str]] = []
    webhook_calls: list[str] = []

    async def _apply_tg_polling(_app: Any, changed_keys: list[str], *, log: Any = None) -> None:
        polling_calls.append(list(changed_keys))

    async def _ensure_webhook() -> None:
        webhook_calls.append("ensure_webhook")

    async def _delete_webhook() -> None:
        webhook_calls.append("delete_webhook")

    monkeypatch.setattr(
        usecases,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_MODE="webhook",
            TG_BOT_INBOUND_ENABLED="false",
            TG_BOT_TOKEN="token-1",
            TG_BOT_WEBHOOK_URL="https://example.test/tg/webhook/secret",
            TG_BOT_WEBHOOK_DROP_PENDING_UPDATES=False,
        ),
    )
    monkeypatch.setattr(usecases, "build_base_notifier", lambda _settings: object())
    monkeypatch.setattr(usecases, "HookedNotifier", lambda _base, _on_sent: object())
    monkeypatch.setattr(usecases, "build_notifier", lambda _settings, *, downstream, task_registry: object())
    monkeypatch.setattr(usecases, "apply_tg_polling", _apply_tg_polling)
    monkeypatch.setattr(webhook_setup, "ensure_webhook", _ensure_webhook)
    monkeypatch.setattr(webhook_setup, "delete_webhook", _delete_webhook, raising=False)

    await usecases.apply_runtime_settings(SimpleNamespace(state=SimpleNamespace()), ["TG_BOT_INBOUND_ENABLED"], log=_Log())

    assert polling_calls == [["TG_BOT_INBOUND_ENABLED"]]
    assert webhook_calls == ["delete_webhook"]
