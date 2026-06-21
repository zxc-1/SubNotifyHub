from __future__ import annotations

import pytest

from crawler.queue.offline import pick_one_offline_task


@pytest.mark.asyncio
async def test_pick_one_offline_task_returns_none_when_queue_empty() -> None:
    class EmptySQLiteLikePool:
        async def fetchone_optional(self, _sql: str, *_args):
            return None

        async def fetchone(self, _sql: str, *_args):
            raise KeyError("row_not_found")

    result = await pick_one_offline_task(EmptySQLiteLikePool(), worker_id="worker-1")

    assert result is None
