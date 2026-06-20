from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg_bot.features.cloud115 import offline_submit_poll


@pytest.mark.asyncio
async def test_poll_tasks_does_not_sleep_after_final_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    class _Client:
        async def fetch_task_list(self, page: int = 1):
            return {"page": page}

    async def _sleep(interval: float) -> None:
        sleeps.append(interval)

    monkeypatch.setattr(offline_submit_poll, "_resp_module", lambda: SimpleNamespace(deep_walk=lambda _resp: []))
    monkeypatch.setattr(offline_submit_poll.asyncio, "sleep", _sleep)

    tasks = await offline_submit_poll.poll_tasks(_Client(), tries=1, interval=5.0)

    assert tasks == []
    assert sleeps == []
