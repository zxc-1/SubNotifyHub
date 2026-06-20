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


class _Whitelist:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []

    async def add_file(self, file_id: str, path: str, reason: str | None = None) -> None:
        self.calls.append((file_id, path, reason))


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
async def test_add_to_whitelist_passes_file_id_and_path(monkeypatch: pytest.MonkeyPatch) -> None:
    whitelist = _Whitelist()
    monkeypatch.setattr(
        "services.dedup.services.whitelist.get_whitelist_manager",
        lambda: whitelist,
    )

    service = FileOpsService(task_store=_TaskStore([_group()]))

    assert await service.add_to_whitelist("file-1", "task-1") is True
    assert whitelist.calls == [("file-1", "/media/a.mkv", "手动添加: a.mkv")]


@pytest.mark.asyncio
async def test_add_files_to_whitelist_batch_passes_file_id_and_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    whitelist = _Whitelist()
    monkeypatch.setattr(
        "services.dedup.services.whitelist.get_whitelist_manager",
        lambda: whitelist,
    )

    service = FileOpsService(task_store=_TaskStore([_group()]))

    result: dict[str, Any] = await service.add_files_to_whitelist_batch(
        ["file-1", "file-2"],
        "task-1",
    )

    assert result == {"success_count": 2, "failed_count": 0, "failed_ids": []}
    assert whitelist.calls == [
        ("file-1", "/media/a.mkv", "手动添加: a.mkv"),
        ("file-2", "/media/b.mkv", "手动添加: b.mkv"),
    ]


@pytest.mark.asyncio
async def test_add_files_to_whitelist_batch_reads_task_results_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    whitelist = _Whitelist()
    monkeypatch.setattr(
        "services.dedup.services.whitelist.get_whitelist_manager",
        lambda: whitelist,
    )

    task_store = _TaskStore([_group()])
    service = FileOpsService(task_store=task_store)

    result = await service.add_files_to_whitelist_batch(["file-1", "file-2"], "task-1")

    assert result == {"success_count": 2, "failed_count": 0, "failed_ids": []}
    assert task_store.get_results_calls == 1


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
async def test_clean_file_returns_stable_error_code_for_not_found() -> None:
    service = FileOpsService(task_store=_TaskStore([_group()]))

    result = await service.clean_file("missing-file", "trash", task_id="task-1")

    assert result.success is False
    assert result.error_code == "not_found"
