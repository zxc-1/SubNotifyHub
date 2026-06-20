from __future__ import annotations

from typing import Any

import pytest

from services.dedup.models import CleanRequest, DuplicateGroup, MediaFile
from services.dedup.services.cleaner import Cleaner
from services.dedup.stores import task_store as task_store_module


@pytest.mark.asyncio
async def test_preview_clean_hydrates_cache_from_task_id(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_file = MediaFile(
        file_id="f1",
        path="/movies/a.mkv",
        name="a.mkv",
        size=1024,
    )
    fake_group = DuplicateGroup(
        group_id="g1",
        media_title="A",
        media_id="mid-a",
        media_type="movie",
        files=[fake_file],
        recommended_file_id="f1",
    )

    class _FakeStore:
        async def get_results(self, task_id: str) -> Any:
            assert task_id == "scan-1"
            return [fake_group]

        async def get_latest_completed_task(self) -> Any:
            raise AssertionError("task_id should avoid latest-task fallback")

    class _Whitelist:
        async def is_path_protected(self, path: str) -> bool:
            return path == "/movies/a.mkv"

    monkeypatch.setattr(task_store_module, "get_task_store", lambda: _FakeStore())

    cleaner = Cleaner(whitelist_manager=_Whitelist())
    result = await cleaner.preview_clean(
        CleanRequest(file_ids=["f1"], action="trash", task_id="scan-1"),
    )

    assert result.skipped_count == 1
    assert result.file_details[0].reason == "白名单保护"
    assert result.file_details[0].size == 1024


@pytest.mark.asyncio
async def test_preview_clean_clears_stale_cache_when_latest_results_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    stale_file = MediaFile(
        file_id="f1",
        path="/stale/a.mkv",
        name="a.mkv",
        size=123,
    )
    stale_group = DuplicateGroup(
        group_id="g-stale",
        media_title="Stale",
        media_id="mid-stale",
        media_type="movie",
        files=[stale_file],
        recommended_file_id="f1",
    )

    class _Task:
        task_id = "scan-empty"

    class _FakeStore:
        async def get_results(self, task_id: str) -> Any:
            if task_id == "scan-1":
                return [stale_group]
            if task_id == "scan-empty":
                return []
            raise AssertionError(f"unexpected task_id: {task_id}")

        async def get_latest_completed_task(self) -> Any:
            return _Task()

    monkeypatch.setattr(task_store_module, "get_task_store", lambda: _FakeStore())

    cleaner = Cleaner()
    first = await cleaner.preview_clean(CleanRequest(file_ids=["f1"], action="trash", task_id="scan-1"))
    assert first.file_details[0].path == "/stale/a.mkv"
    assert first.file_details[0].status == "pending"

    second = await cleaner.preview_clean(CleanRequest(file_ids=["f1"], action="trash"))

    assert second.file_details[0].path == ""
    assert second.file_details[0].size == 0
    assert second.file_details[0].status == "skipped"
    assert second.file_details[0].reason == "文件信息不存在"


@pytest.mark.asyncio
async def test_preview_clean_clears_stale_task_cache_when_task_store_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    stale_file = MediaFile(
        file_id="f1",
        path="/stale/a.mkv",
        name="a.mkv",
        size=123,
    )
    stale_group = DuplicateGroup(
        group_id="g-stale",
        media_title="Stale",
        media_id="mid-stale",
        media_type="movie",
        files=[stale_file],
        recommended_file_id="f1",
    )

    class _WarmStore:
        async def get_results(self, task_id: str) -> Any:
            assert task_id == "scan-1"
            return [stale_group]

        async def get_latest_completed_task(self) -> Any:
            raise AssertionError("explicit task_id should avoid latest-task fallback")

    class _BrokenStore:
        async def get_results(self, task_id: str) -> Any:
            assert task_id == "scan-2"
            raise OSError("task store unavailable")

        async def get_latest_completed_task(self) -> Any:
            raise AssertionError("explicit task_id should avoid latest-task fallback")

    monkeypatch.setattr(task_store_module, "get_task_store", lambda: _WarmStore())

    cleaner = Cleaner()
    first = await cleaner.preview_clean(CleanRequest(file_ids=["f1"], action="trash", task_id="scan-1"))
    assert first.file_details[0].path == "/stale/a.mkv"
    assert first.file_details[0].status == "pending"

    monkeypatch.setattr(task_store_module, "get_task_store", lambda: _BrokenStore())

    second = await cleaner.preview_clean(CleanRequest(file_ids=["f1"], action="trash", task_id="scan-2"))

    assert second.file_details[0].path == ""
    assert second.file_details[0].size == 0
    assert second.file_details[0].status == "skipped"
    assert second.file_details[0].reason == "文件信息不存在"


@pytest.mark.asyncio
async def test_preview_clean_preserves_manual_file_cache_when_latest_results_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    manual_file = MediaFile(
        file_id="f-manual",
        path="/manual/a.mkv",
        name="a.mkv",
        size=789,
    )

    class _FakeStore:
        async def get_results(self, task_id: str) -> Any:
            raise AssertionError(f"unexpected task_id: {task_id}")

        async def get_latest_completed_task(self) -> Any:
            return None

    monkeypatch.setattr(task_store_module, "get_task_store", lambda: _FakeStore())

    cleaner = Cleaner()
    cleaner.set_file_cache([manual_file])

    result = await cleaner.preview_clean(CleanRequest(file_ids=["f-manual"], action="trash"))

    assert result.success_count == 1
    assert result.released_size == 789
    assert result.file_details[0].path == "/manual/a.mkv"
    assert result.file_details[0].status == "pending"


@pytest.mark.asyncio
async def test_preview_clean_rebuilds_cache_when_task_results_shrink(monkeypatch: pytest.MonkeyPatch) -> None:
    first_file = MediaFile(file_id="f1", path="/scan-one/a.mkv", name="a.mkv", size=123)
    second_file = MediaFile(file_id="f2", path="/scan-two/b.mkv", name="b.mkv", size=456)
    first_group = DuplicateGroup(
        group_id="g1",
        media_title="First",
        media_id="mid-first",
        media_type="movie",
        files=[first_file],
        recommended_file_id="f1",
    )
    second_group = DuplicateGroup(
        group_id="g2",
        media_title="Second",
        media_id="mid-second",
        media_type="movie",
        files=[second_file],
        recommended_file_id="f2",
    )

    class _FakeStore:
        async def get_results(self, task_id: str) -> Any:
            if task_id == "scan-1":
                return [first_group, second_group]
            if task_id == "scan-2":
                return [second_group]
            raise AssertionError(f"unexpected task_id: {task_id}")

        async def get_latest_completed_task(self) -> Any:
            raise AssertionError("explicit task_id should avoid latest-task fallback")

    monkeypatch.setattr(task_store_module, "get_task_store", lambda: _FakeStore())

    cleaner = Cleaner()
    first = await cleaner.preview_clean(CleanRequest(file_ids=["f1", "f2"], action="trash", task_id="scan-1"))
    assert [item.path for item in first.file_details] == ["/scan-one/a.mkv", "/scan-two/b.mkv"]

    second = await cleaner.preview_clean(CleanRequest(file_ids=["f1", "f2"], action="trash", task_id="scan-2"))

    assert [(item.file_id, item.path, item.status) for item in second.file_details] == [
        ("f1", "", "skipped"),
        ("f2", "/scan-two/b.mkv", "pending"),
    ]
