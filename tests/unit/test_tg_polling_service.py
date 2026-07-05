from __future__ import annotations

import asyncio

import pytest

from tg_bot.services import tg_polling_service


def test_private_command_menu_describes_crawler_without_queue_run() -> None:
    from tg_bot.infra import polling

    commands = polling._build_commands_private()
    crawler = next(command for command in commands if command["command"] == "crawler")

    assert crawler["description"] == "采集投递"
    assert "立即执行" not in crawler["description"]
    assert all(command["command"] != "crun" for command in commands)


@pytest.mark.asyncio
async def test_stop_forced_cancel_swallows_cancelled_error_and_clears_state(monkeypatch: pytest.MonkeyPatch) -> None:
    service = tg_polling_service.TgPollingService(registry=object())  # type: ignore[arg-type]
    stop_evt = asyncio.Event()
    task = asyncio.create_task(asyncio.sleep(60))
    service._stop_evt = stop_evt
    service._task = task

    monkeypatch.setattr(tg_polling_service, "get_timeout", lambda _category: 0.01)

    await service.stop()

    assert stop_evt.is_set()
    assert task.done()
    assert task.cancelled()
    assert service._task is None
    assert service._stop_evt is None


@pytest.mark.asyncio
async def test_stop_keeps_state_when_force_cancel_does_not_finish(monkeypatch: pytest.MonkeyPatch) -> None:
    class _StuckTask:
        cancelled = False

        def done(self) -> bool:
            return False

        def cancel(self) -> None:
            self.cancelled = True

    service = tg_polling_service.TgPollingService(registry=object())  # type: ignore[arg-type]
    stop_evt = asyncio.Event()
    task = _StuckTask()
    service._stop_evt = stop_evt
    service._task = task  # type: ignore[assignment]
    wait_calls = 0

    async def fake_wait_for(_awaitable, *, timeout):  # type: ignore[no-untyped-def]
        nonlocal wait_calls
        wait_calls += 1
        raise asyncio.TimeoutError

    monkeypatch.setattr(tg_polling_service.asyncio, "wait_for", fake_wait_for)
    monkeypatch.setattr(tg_polling_service, "get_timeout", lambda _category: 0.01)

    await service.stop()

    assert stop_evt.is_set()
    assert task.cancelled is True
    assert wait_calls == 2
    assert service._task is task
    assert service._stop_evt is stop_evt


@pytest.mark.asyncio
async def test_stop_propagates_outer_cancellation() -> None:
    service = tg_polling_service.TgPollingService(registry=object())  # type: ignore[arg-type]
    stop_evt = asyncio.Event()
    task = asyncio.create_task(asyncio.sleep(60))
    service._stop_evt = stop_evt
    service._task = task

    stop_task = asyncio.create_task(service.stop())
    while not stop_evt.is_set():
        await asyncio.sleep(0)
    stop_task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await stop_task

    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_start_treats_string_false_inbound_as_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    created: list[object] = []

    class Registry:
        async def create_task(self, coro, *, name=None):  # type: ignore[no-untyped-def]
            created.append((coro, name))
            coro.close()
            return asyncio.create_task(asyncio.sleep(0))

    monkeypatch.setattr(
        tg_polling_service,
        "get_settings",
        lambda: SimpleNamespace(TG_BOT_MODE="polling", TG_BOT_INBOUND_ENABLED="false", TG_BOT_TOKEN="token"),
    )

    service = tg_polling_service.TgPollingService(registry=Registry())

    await service.start()

    assert created == []
    assert service._task is None


@pytest.mark.asyncio
async def test_run_polling_treats_string_false_inbound_as_idle(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from tg_bot.infra import polling

    stop_evt = asyncio.Event()
    idle_calls: list[tuple[bool, str]] = []

    monkeypatch.setattr(
        polling,
        "get_settings",
        lambda: SimpleNamespace(TG_BOT_MODE="polling", TG_BOT_INBOUND_ENABLED="false", TG_BOT_TOKEN="token"),
    )

    async def idle_once(_runtime, *, token: str, enabled: bool, mode: str):  # type: ignore[no-untyped-def]
        idle_calls.append((enabled, mode))
        stop_evt.set()

    get_updates_called = False

    async def no_activate(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    async def no_get_updates(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        nonlocal get_updates_called
        get_updates_called = True
        stop_evt.set()
        return []

    async def no_save_final_offset(_runtime):  # type: ignore[no-untyped-def]
        return None

    monkeypatch.setattr(polling, "_enter_polling_idle_state", idle_once)
    monkeypatch.setattr(polling, "_activate_polling", no_activate)
    monkeypatch.setattr(polling, "tg_get_updates", no_get_updates)
    monkeypatch.setattr(polling, "_save_final_offset", no_save_final_offset)

    await polling.run_polling(stop_evt)

    assert idle_calls == [(False, "polling")]
    assert get_updates_called is False


@pytest.mark.asyncio
async def test_ensure_polling_mode_respects_string_false_drop_pending(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from tg_bot.infra import polling

    payloads: list[dict[str, bool]] = []

    monkeypatch.setattr(
        polling,
        "get_settings",
        lambda: SimpleNamespace(TG_BOT_MODE="polling", TG_BOT_POLL_DROP_PENDING_UPDATES="false"),
    )

    async def fake_tg_call_json(_method: str, *, token=None, json_payload=None):  # type: ignore[no-untyped-def]
        payloads.append(dict(json_payload or {}))
        return {"ok": True}

    monkeypatch.setattr(polling, "tg_call_json", fake_tg_call_json)

    await polling.ensure_polling_mode(token="token")

    assert payloads == [{"drop_pending_updates": False}]


@pytest.mark.asyncio
async def test_ensure_bot_commands_does_not_cache_token_when_set_commands_returns_non_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import polling

    calls: list[tuple[str, dict[str, object]]] = []

    async def fake_tg_call_json(_method: str, *, token=None, json_payload=None):  # type: ignore[no-untyped-def]
        assert token == "token-a"
        calls.append((_method, dict(json_payload or {})))
        if len(calls) == 1:
            return {"ok": False, "description": "Bad Request: invalid command"}
        return {"ok": True, "result": True}

    monkeypatch.setattr(polling, "_COMMANDS_SYNCED_FOR_TOKEN", "")
    monkeypatch.setattr(polling, "tg_call_json", fake_tg_call_json)

    await polling.ensure_bot_commands("token-a")

    assert polling._COMMANDS_SYNCED_FOR_TOKEN == ""
    assert len(calls) == 2

    await polling.ensure_bot_commands("token-a")

    assert len(calls) == 4
