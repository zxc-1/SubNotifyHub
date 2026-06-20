from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import services.dedup as dedup_module
from services.dedup.api.history import get_scan_history, load_scan_history
from services.dedup.models import DuplicateGroup, ScanOptions
from services.dedup.services import scanner_finalize
from services.dedup.stores.scan_store import ScanStore
from services.dedup.stores.task_store import TaskStore


class _Request:
    pass


@pytest.mark.asyncio
async def test_completed_scan_is_persisted_and_visible_in_history(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    store = ScanStore(str(tmp_path / "scan_history.db"))
    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: store)

    collect_module = scanner_finalize._scanner_collect_module()
    grouping_module = scanner_finalize._scanner_grouping_module()
    groups = [
        DuplicateGroup(
            group_id="group-1",
            media_title="Movie",
            media_id="tmdb-1",
            media_type="movie",
            file_count=2,
            total_size=300,
            reclaimable_size=123,
        )
    ]

    async def collect_files(*_args: Any, **_kwargs: Any) -> tuple[list[dict[str, Any]], None]:
        return [{"file_id": "file-1", "path": "/tmp/movie.mkv", "size": 123}], None

    async def update_incremental_state(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def group_duplicates(*_args: Any, **_kwargs: Any) -> list[DuplicateGroup]:
        return groups

    monkeypatch.setattr(collect_module, "collect_files", collect_files)
    monkeypatch.setattr(collect_module, "update_incremental_state", update_incremental_state)
    monkeypatch.setattr(grouping_module, "group_duplicates", group_duplicates)

    task_store = TaskStore()
    task = await task_store.create_task(scan_target="all")
    scanner = SimpleNamespace(
        _task_store=task_store,
        _running_tasks={task.task_id: object()},
        _cancel_flags={},
        _pause_flags={task.task_id: False},
        _pause_events={task.task_id: object()},
        _scan_stats={task.task_id: {"count": 1}},
    )
    options = ScanOptions(target="all")

    await scanner_finalize.run_scan(scanner, task.task_id, options)

    history = await get_scan_history(_Request(), page=1, page_size=20, status=None, user="admin")
    assert isinstance(history, dict)
    assert history["success"] is True
    assert history["data"]["total_count"] == 1
    assert history["data"]["entries"][0]["task_id"] == task.task_id

    loaded = await load_scan_history(_Request(), task_id=task.task_id, user="admin")
    assert isinstance(loaded, dict)
    assert loaded["success"] is True
    assert loaded["data"]["summary"]["duplicate_groups"] == 1
    assert loaded["data"]["summary"]["reclaimable_size"] == 123
