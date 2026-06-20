from __future__ import annotations

import asyncio

from services.dedup.models import ScanTaskStatus
from services.dedup.stores.task_store import TaskStore


def test_latest_active_task_sorts_missing_and_iso_z_timestamps() -> None:
    async def _go() -> None:
        store = TaskStore()
        store._tasks = {  # targeted unit setup for legacy/corrupt persisted states
            "missing-time": ScanTaskStatus(task_id="missing-time", status="pending", created_at=None),
            "newer": ScanTaskStatus(
                task_id="newer",
                status="running",
                created_at="2026-06-08T11:59:00Z",
                started_at="2026-06-08T12:00:00Z",
            ),
        }

        latest = await store.get_latest_active_task()

        assert latest is not None
        assert latest.task_id == "newer"

    asyncio.run(_go())


def test_latest_active_task_falls_back_to_created_at_when_started_at_is_invalid() -> None:
    async def _go() -> None:
        store = TaskStore()
        store._tasks = {  # targeted unit setup for legacy/corrupt persisted states
            "older-valid": ScanTaskStatus(
                task_id="older-valid",
                status="running",
                created_at="2026-06-08T09:00:00Z",
                started_at="2026-06-08T10:00:00Z",
            ),
            "recent-invalid-start": ScanTaskStatus(
                task_id="recent-invalid-start",
                status="running",
                created_at="2026-06-08T12:00:00Z",
                started_at="not-a-date",
            ),
        }

        latest = await store.get_latest_active_task()

        assert latest is not None
        assert latest.task_id == "recent-invalid-start"

    asyncio.run(_go())


def test_list_tasks_sorts_pending_tasks_by_created_at_desc() -> None:
    async def _go() -> None:
        store = TaskStore()
        store._tasks = {  # targeted unit setup for stable ordering without sleeping
            "zzz": ScanTaskStatus(task_id="zzz", status="pending", created_at="2026-06-08T09:00:00Z"),
            "aaa": ScanTaskStatus(task_id="aaa", status="pending", created_at="2026-06-08T12:00:00Z"),
        }

        tasks = await store.list_tasks(status="pending")

        assert [task.task_id for task in tasks] == ["aaa", "zzz"]

    asyncio.run(_go())


def test_latest_completed_task_sorts_mixed_iso_offsets_by_utc_time() -> None:
    async def _go() -> None:
        store = TaskStore()
        store._tasks = {  # targeted unit setup for legacy/migrated mixed timestamp forms
            "lexicographic-newer": ScanTaskStatus(
                task_id="lexicographic-newer",
                status="completed",
                completed_at="2026-01-01T00:30:00+00:00",
            ),
            "actual-newer": ScanTaskStatus(
                task_id="actual-newer",
                status="completed",
                completed_at="2025-12-31T20:00:00-05:00",
            ),
        }

        latest = await store.get_latest_completed_task()

        assert latest is not None
        assert latest.task_id == "actual-newer"

    asyncio.run(_go())
