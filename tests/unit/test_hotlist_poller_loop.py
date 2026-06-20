from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from douban_hotlist import poller

pytestmark = pytest.mark.asyncio


async def test_run_poll_loop_reloads_settings_each_cycle(monkeypatch: pytest.MonkeyPatch) -> None:
    stop_evt = asyncio.Event()
    settings_calls: list[bool] = []
    process_calls: list[str] = []

    def fake_get_settings() -> SimpleNamespace:
        enabled = len(settings_calls) == 0
        settings_calls.append(enabled)
        return SimpleNamespace(
            HOTLIST_ENABLED=enabled,
            HOTLIST_POLL_INTERVAL_SEC=1,
            HOTLIST_POLL_JITTER_RATIO=0,
        )

    async def fake_process_one_list(*, list_key: str, list_url: str, task_registry=None) -> None:
        del list_url, task_registry
        process_calls.append(list_key)
        if len(process_calls) >= 2:
            stop_evt.set()

    async def fake_wait_for(awaitable, *, timeout: float):  # type: ignore[no-untyped-def]
        del timeout
        close = getattr(awaitable, "close", None)
        if callable(close):
            close()
        raise asyncio.TimeoutError

    monkeypatch.setattr(poller, "get_settings", fake_get_settings)
    monkeypatch.setattr(poller, "list_distinct_list_keys", lambda: ["hk"])
    monkeypatch.setattr(poller, "list_subscribers", lambda _list_key: [{"list_url": "https://example.com/hk"}])
    monkeypatch.setattr(poller, "process_one_list", fake_process_one_list)
    monkeypatch.setattr(poller.asyncio, "wait_for", fake_wait_for)

    await poller.run_poll_loop(stop_evt=stop_evt)

    assert settings_calls == [True, False]
    assert process_calls == ["hk"]


async def test_run_poll_loop_respects_zero_jitter_ratio(monkeypatch: pytest.MonkeyPatch) -> None:
    stop_evt = asyncio.Event()
    settings_calls = 0
    timeouts: list[float] = []

    def fake_get_settings() -> SimpleNamespace:
        nonlocal settings_calls
        settings_calls += 1
        return SimpleNamespace(
            HOTLIST_ENABLED=settings_calls == 1,
            HOTLIST_POLL_INTERVAL_SEC=10,
            HOTLIST_POLL_JITTER_RATIO=0,
        )

    async def fake_process_one_list(*, list_key: str, list_url: str, task_registry=None) -> None:
        del list_key, list_url, task_registry

    async def fake_wait_for(awaitable, *, timeout: float):  # type: ignore[no-untyped-def]
        timeouts.append(timeout)
        close = getattr(awaitable, "close", None)
        if callable(close):
            close()
        raise asyncio.TimeoutError

    monkeypatch.setattr(poller, "get_settings", fake_get_settings)
    monkeypatch.setattr(poller, "list_distinct_list_keys", lambda: ["hk"])
    monkeypatch.setattr(poller, "list_subscribers", lambda _list_key: [{"list_url": "https://example.com/hk"}])
    monkeypatch.setattr(poller, "process_one_list", fake_process_one_list)
    monkeypatch.setattr(poller.random, "random", lambda: 1.0)
    monkeypatch.setattr(poller.asyncio, "wait_for", fake_wait_for)

    await poller.run_poll_loop(stop_evt=stop_evt)

    assert timeouts == [10.0]


async def test_run_poll_loop_continues_after_bad_chat_id_row(monkeypatch: pytest.MonkeyPatch) -> None:
    stop_evt = asyncio.Event()
    process_calls: list[str] = []

    def fake_get_settings() -> SimpleNamespace:
        return SimpleNamespace(
            HOTLIST_ENABLED=True,
            HOTLIST_POLL_INTERVAL_SEC=1,
            HOTLIST_POLL_JITTER_RATIO=0,
        )

    def fake_list_subscribers(list_key: str):  # type: ignore[no-untyped-def]
        if list_key == "bad":
            raise ValueError("invalid literal for int() with base 10: 'oops'")
        return [{"list_url": "https://example.com/ok"}]

    async def fake_process_one_list(*, list_key: str, list_url: str, task_registry=None) -> None:
        del list_url, task_registry
        process_calls.append(list_key)
        stop_evt.set()

    async def fake_wait_for(awaitable, *, timeout: float):  # type: ignore[no-untyped-def]
        del timeout
        close = getattr(awaitable, "close", None)
        if callable(close):
            close()
        stop_evt.set()
        raise asyncio.TimeoutError

    monkeypatch.setattr(poller, "get_settings", fake_get_settings)
    monkeypatch.setattr(poller, "list_distinct_list_keys", lambda: ["bad", "ok"])
    monkeypatch.setattr(poller, "list_subscribers", fake_list_subscribers)
    monkeypatch.setattr(poller, "process_one_list", fake_process_one_list)
    monkeypatch.setattr(poller.asyncio, "wait_for", fake_wait_for)

    await poller.run_poll_loop(stop_evt=stop_evt)

    assert process_calls == ["ok"]
