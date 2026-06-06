from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tg_bot.infra.outbox import TgOutbox

pytestmark = pytest.mark.asyncio


async def test_queue_full_bypass_runs_outside_loop_state_lock(monkeypatch) -> None:
    outbox = TgOutbox()
    metrics_calls: list[tuple[str, dict[str, str] | None]] = []
    monkeypatch.setattr(
        "tg_bot.infra.outbox.get_settings",
        lambda: SimpleNamespace(TG_OUTBOX_ENABLED=True, TG_OUTBOX_MAX_PER_CHAT=1),
    )
    monkeypatch.setattr("tg_bot.infra.outbox.metrics.inc", lambda name, labels=None: metrics_calls.append((name, labels)))
    state = outbox._state()
    queue: asyncio.Queue[object] = asyncio.Queue(maxsize=1)
    queue.put_nowait(object())
    state.queues[123] = queue

    async def fn():
        assert not state.lock.locked()
        return {"ok": True}

    assert await outbox.submit(123, fn, label="full") == {"ok": True}
    assert metrics_calls == [("tg_outbox_bypass", {"reason": "queue_full"})]
