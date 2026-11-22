from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from crawler import loop_terminal_flow


class RecordingPool:
    def __init__(self) -> None:
        self.updates: list[tuple[str, tuple[object, ...]]] = []

    async def execute(self, query: str, *args: object) -> None:
        self.updates.append((query, args))

    async def fetchrow(self, *_args: object) -> dict[str, str]:
        return {"title": "Synthetic title"}


@pytest.mark.asyncio
@pytest.mark.parametrize("attempts", [0, 12, 30])
async def test_query_failure_updates_once_without_marking_task_missing(monkeypatch, attempts: int) -> None:
    pool = RecordingPool()
    client = SimpleNamespace(fetch_task_list=AsyncMock(side_effect=TimeoutError("synthetic timeout")))
    notified = AsyncMock()
    monkeypatch.setattr(loop_terminal_flow, "try_notify_delivery", notified)

    await loop_terminal_flow.poll_one_115_task(
        pool=pool,
        cfg=SimpleNamespace(),
        client=client,
        task={"id": "task-1", "article_id": 1, "remote_task_id": "a" * 40, "poll_attempts": attempts},
        logger=SimpleNamespace(warn=lambda *_args, **_kwargs: None, fail=lambda *_args, **_kwargs: None),
    )

    assert len(pool.updates) == 1
    query, args = pool.updates[0]
    assert args[1] == "unknown"
    assert "synthetic timeout" in args
    assert "poll_attempts=poll_attempts+1" in query
    assert "status='failed'" not in query
    assert notified.await_count == 0


@pytest.mark.asyncio
async def test_successful_query_with_missing_task_can_reach_failed_terminal(monkeypatch) -> None:
    pool = RecordingPool()
    client = SimpleNamespace(fetch_task_list=AsyncMock(return_value={}))
    notified = AsyncMock()
    monkeypatch.setattr(loop_terminal_flow, "try_notify_delivery", notified)

    await loop_terminal_flow.poll_one_115_task(
        pool=pool,
        cfg=SimpleNamespace(),
        client=client,
        task={"id": "task-1", "article_id": 1, "remote_task_id": "a" * 40, "poll_attempts": 12},
        logger=SimpleNamespace(warn=lambda *_args, **_kwargs: None, fail=lambda *_args, **_kwargs: None),
    )

    assert len(pool.updates) == 1
    query, args = pool.updates[0]
    assert args[1] == "failed"
    assert "status='failed'" in query
    assert notified.await_count == 1
