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

    def detail(self, *_args: Any, **_kwargs: Any) -> None:
        return None


@pytest.mark.asyncio
async def test_apply_tg_polling_restarts_managed_service_when_drop_pending_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.runtime import usecases

    calls: list[str] = []

    class _ManagedPollingService:
        name = "tg_polling"
        running = True

        async def start(self) -> None:
            calls.append("start")
            self.running = True

        async def stop(self) -> None:
            calls.append("stop")
            self.running = False

    monkeypatch.setattr(
        usecases,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED=True,
            TG_BOT_MODE="polling",
            TG_BOT_TOKEN="token-1",
        ),
    )

    app = SimpleNamespace(state=SimpleNamespace(service_manager=SimpleNamespace(services=[_ManagedPollingService()])))

    await usecases.apply_tg_polling(app, ["TG_BOT_POLL_DROP_PENDING_UPDATES"], log=_Log())

    assert calls == ["stop", "start"]


@pytest.mark.asyncio
async def test_apply_tg_polling_treats_string_false_inbound_as_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.runtime import usecases

    calls: list[str] = []

    class _ManagedPollingService:
        name = "tg_polling"
        running = False

        async def start(self) -> None:
            calls.append("start")
            self.running = True

        async def stop(self) -> None:
            calls.append("stop")
            self.running = False

    monkeypatch.setattr(
        usecases,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED="false",
            TG_BOT_MODE="polling",
            TG_BOT_TOKEN="token-1",
        ),
    )

    app = SimpleNamespace(state=SimpleNamespace(service_manager=SimpleNamespace(services=[_ManagedPollingService()])))

    await usecases.apply_tg_polling(app, ["TG_BOT_INBOUND_ENABLED"], log=_Log())

    assert calls == ["stop"]
