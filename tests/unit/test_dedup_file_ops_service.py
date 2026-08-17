from __future__ import annotations

from typing import Any

import pytest

from services.dedup.models import DuplicateGroup, MediaFile
from services.dedup.services.file_ops import FileOpsService


class _TaskStore:
    def __init__(self, groups: list[DuplicateGroup]) -> None:
        self._groups = groups
        self.get_results_calls = 0

    async def get_results(self, task_id: str) -> list[DuplicateGroup]:
        assert task_id == "task-1"
        self.get_results_calls += 1
        return self._groups


class _LatestFallbackTaskStore:
    def __init__(self, groups: list[DuplicateGroup]) -> None:
        self._groups = groups
        self.latest_calls = 0
        self.result_calls: list[str] = []

    async def get_results(self, task_id: str) -> list[DuplicateGroup]:
        self.result_calls.append(task_id)
        return self._groups

    async def get_latest_completed_task(self) -> Any:
        self.latest_calls += 1
        return type("Task", (), {"task_id": "latest-task"})()


def _group() -> DuplicateGroup:
    return DuplicateGroup(
        group_id="group-1",
        media_title="Smoke",
        media_id="media-1",
        media_type="movie",
        files=[
            MediaFile(file_id="file-1", path="/media/a.mkv", name="a.mkv", size=100),
            MediaFile(file_id="file-2", path="/media/b.mkv", name="b.mkv", size=200),
        ],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("blank_task_id", ["", "   "])
async def test_get_file_detail_does_not_fallback_to_latest_when_task_id_blank(blank_task_id: str) -> None:
    task_store = _LatestFallbackTaskStore([_group()])
    service = FileOpsService(task_store=task_store)

    detail = await service.get_file_detail("file-1", blank_task_id)

    assert detail is None
    assert task_store.latest_calls == 0
    assert task_store.result_calls == []


@pytest.mark.asyncio
async def test_clean_file_does_not_lookup_missing_file_on_legacy_path() -> None:
    service = FileOpsService(task_store=_TaskStore([_group()]))

    result = await service.clean_file("missing-file", "trash", task_id="task-1")

    assert result.success is False
    assert result.error_code == "legacy_clean_disabled"


@pytest.mark.asyncio
async def test_clean_file_legacy_destructive_path_is_disabled() -> None:
    service = FileOpsService(task_store=_TaskStore([_group()]))

    result = await service.clean_file("file-1", "trash", task_id="task-1")

    assert result.success is False
    assert result.error_code == "legacy_clean_disabled"
    assert result.released_size == 0
