from __future__ import annotations

from typing import Any

import pytest

from services.dedup.models import DuplicateGroup, MediaFile
from services.dedup.services.file_ops import FileOpsService


class _TaskStore:
    def __init__(self, groups: list[DuplicateGroup]) -> None:
        self._groups = groups

    async def get_results(self, task_id: str) -> list[DuplicateGroup]:
        assert task_id == "task-1"
        return self._groups


class _Whitelist:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []

    async def add_file(self, file_id: str, path: str, reason: str | None = None) -> None:
        self.calls.append((file_id, path, reason))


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
