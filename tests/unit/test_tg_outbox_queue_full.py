from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from tg_bot.infra import outbox as outbox_module
from tg_bot.infra.outbox import TgOutbox

pytestmark = pytest.mark.asyncio


async def test_outbox_metrics_failure_does_not_abort_queued_send(monkeypatch) -> None:
    outbox = TgOutbox()
    state = outbox_module._LoopState()
    queue: asyncio.Queue[outbox_module._Job] = asyncio.Queue()
    fut = asyncio.get_running_loop().create_future()
    calls: list[str] = []

    async def send() -> dict[str, Any]:
        calls.append("send")
        return {"ok": True}

    job = outbox_module._Job(fn=send, fut=fut, label="demo", created_at=0.0)
    queue.put_nowait(job)

    def fail_metrics(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("metrics down")

    monkeypatch.setattr("tg_bot.infra.outbox.metrics.inc", fail_metrics)

    await outbox._run_queued_job(123, queue, job, state)

    assert calls == ["send"]
    assert fut.done()
    assert fut.result() == {"ok": True}


async def test_queue_full_applies_backpressure_instead_of_bypassing_chat_order(monkeypatch) -> None:
    outbox = TgOutbox()
    monkeypatch.setattr(
        "tg_bot.infra.outbox.get_settings",
        lambda: SimpleNamespace(TG_OUTBOX_ENABLED=True, TG_OUTBOX_MAX_PER_CHAT=1),
    )
    monkeypatch.setattr("tg_bot.infra.outbox.metrics.inc", lambda *_args, **_kwargs: None)

    release_first = asyncio.Event()
    calls: list[str] = []

    async def first() -> dict[str, Any]:
        calls.append("first:start")
        await release_first.wait()
        calls.append("first:end")
        return {"ok": "first"}

    async def second() -> dict[str, Any]:
        calls.append("second")
        return {"ok": "second"}

    async def third() -> dict[str, Any]:
        calls.append("third")
        return {"ok": "third"}

    first_task = asyncio.create_task(outbox.submit(123, first, label="first"))
    second_task: asyncio.Task[dict[str, Any]] | None = None
    third_task: asyncio.Task[dict[str, Any]] | None = None

    try:
        for _ in range(50):
            if calls == ["first:start"]:
                break
            await asyncio.sleep(0.01)
        assert calls == ["first:start"]

        second_task = asyncio.create_task(outbox.submit(123, second, label="second"))
        for _ in range(50):
            queue = outbox._state().queues.get(123)
            if queue is not None and queue.qsize() == 1:
                break
            await asyncio.sleep(0.01)
        queue = outbox._state().queues.get(123)
        assert queue is not None and queue.qsize() == 1

        third_task = asyncio.create_task(outbox.submit(123, third, label="third"))
        await asyncio.sleep(0.05)

        assert calls == ["first:start"]

        release_first.set()
        assert await first_task == {"ok": "first"}
        assert second_task is not None
        assert await second_task == {"ok": "second"}
        assert third_task is not None
        assert await third_task == {"ok": "third"}
        assert calls == ["first:start", "first:end", "second", "third"]
    finally:
        release_first.set()
        pending = [task for task in (first_task, second_task, third_task) if task is not None and not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        workers = [task for task in outbox._state().workers.values() if not task.done()]
        for worker in workers:
            worker.cancel()
        if workers:
            await asyncio.gather(*workers, return_exceptions=True)


async def test_queue_full_backpressure_is_bounded_when_worker_is_stuck(monkeypatch) -> None:
    outbox = TgOutbox()
    monkeypatch.setattr(
        "tg_bot.infra.outbox.get_settings",
        lambda: SimpleNamespace(TG_OUTBOX_ENABLED=True, TG_OUTBOX_MAX_PER_CHAT=1),
    )
    monkeypatch.setattr("tg_bot.infra.outbox.metrics.inc", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("tg_bot.infra.outbox.get_timeout", lambda _category: 0.05)

    never_release = asyncio.Event()
    calls: list[str] = []

    async def first() -> dict[str, Any]:
        calls.append("first:start")
        await never_release.wait()
        return {"ok": "first"}

    async def second() -> dict[str, Any]:
        calls.append("second")
        return {"ok": "second"}

    async def third() -> dict[str, Any]:
        calls.append("third")
        return {"ok": "third"}

    first_task = asyncio.create_task(outbox.submit(123, first, label="first"))
    second_task: asyncio.Task[dict[str, Any]] | None = None

    try:
        for _ in range(50):
            if calls == ["first:start"]:
                break
            await asyncio.sleep(0.01)
        assert calls == ["first:start"]

        second_task = asyncio.create_task(outbox.submit(123, second, label="second"))
        for _ in range(50):
            queue = outbox._state().queues.get(123)
            if queue is not None and queue.qsize() == 1:
                break
            await asyncio.sleep(0.01)

        result = await asyncio.wait_for(outbox.submit(123, third, label="third"), timeout=0.5)

        assert result["ok"] is False
        assert result["description"] == "tg_outbox_backpressure_timeout"
        assert calls == ["first:start"]
    finally:
        never_release.set()
        pending = [task for task in (first_task, second_task) if task is not None and not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        workers = [task for task in outbox._state().workers.values() if not task.done()]
        for worker in workers:
            worker.cancel()
        if workers:
            await asyncio.gather(*workers, return_exceptions=True)
