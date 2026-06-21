from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tg_bot.services import tg_polling_service


@pytest.mark.asyncio
async def test_polling_service_stop_treats_cancelled_task_as_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Registry:
        async def create_task(self, coro, *, name: str):  # type: ignore[no-untyped-def]
            del name
            return asyncio.create_task(coro)

    async def _sleep_forever() -> None:
        await asyncio.sleep(3600)

    service = tg_polling_service.TgPollingService(registry=_Registry())  # type: ignore[arg-type]
    stop_evt = asyncio.Event()
    task = asyncio.create_task(_sleep_forever())
    service._stop_evt = stop_evt
    service._task = task
    monkeypatch.setattr(tg_polling_service, "get_timeout", lambda _category: 0.01)

    await service.stop()

    assert stop_evt.is_set() is True
    assert task.cancelled() is True
    assert service._task is None
    assert service._stop_evt is None


@pytest.mark.asyncio
async def test_polling_service_start_treats_false_string_inbound_flag_as_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Registry:
        async def create_task(self, coro, *, name: str):  # type: ignore[no-untyped-def]
            del name
            coro.close()
            raise AssertionError("disabled inbound flag should not create polling task")

    async def _unexpected_run_polling(_stop_evt: asyncio.Event) -> None:
        raise AssertionError("disabled inbound flag should not run polling")

    monkeypatch.setattr(
        tg_polling_service,
        "get_settings",
        lambda: SimpleNamespace(TG_BOT_MODE="polling", TG_BOT_INBOUND_ENABLED="false", TG_BOT_TOKEN="bot-token"),
    )
    monkeypatch.setattr(tg_polling_service, "run_polling", _unexpected_run_polling)

    service = tg_polling_service.TgPollingService(registry=_Registry())  # type: ignore[arg-type]

    await service.start()

    assert service._task is None
    assert service._stop_evt is None


@pytest.mark.asyncio
async def test_polling_service_start_cleans_state_when_task_creation_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    created = []

    class _Registry:
        async def create_task(self, coro, *, name: str):  # type: ignore[no-untyped-def]
            del name
            created.append(coro)
            raise RuntimeError("registry closed")

    async def _run_polling(_stop_evt: asyncio.Event) -> None:
        await asyncio.sleep(0)

    monkeypatch.setattr(
        tg_polling_service,
        "get_settings",
        lambda: SimpleNamespace(TG_BOT_MODE="polling", TG_BOT_INBOUND_ENABLED=True, TG_BOT_TOKEN="bot-token"),
    )
    monkeypatch.setattr(tg_polling_service, "run_polling", _run_polling)

    service = tg_polling_service.TgPollingService(registry=_Registry())  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="registry closed"):
        await service.start()

    assert service._task is None
    assert service._stop_evt is None
    assert created and created[0].cr_frame is None
