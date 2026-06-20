from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import pytest

from services.dedup.models import DuplicateGroup, MediaFile
from services.dedup.services.errors import OperationLogPersistenceError
from services.dedup.services.file_ops import FileOpsService
from services.dedup.stores.task_store import TaskStore


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _file(file_id: str, *, recommended: bool) -> MediaFile:
    return MediaFile(
        file_id=file_id,
        path=f"/movies/{file_id}.mkv",
        name=f"{file_id}.mkv",
        size=100,
        is_recommended=recommended,
    )


def _group() -> DuplicateGroup:
    files = [_file("keep", recommended=True), _file("clean-me", recommended=False)]
    return DuplicateGroup(
        group_id="group-1",
        media_title="Movie",
        media_id="movie-1",
        media_type="movie",
        match_type="exact",
        file_count=2,
        total_size=200,
        reclaimable_size=100,
        files=files,
        recommended_file_id="keep",
        best_score=90,
        worst_score=40,
        is_exact_duplicate=True,
    )


class _TaskStore(TaskStore):
    async def get_latest_completed_task(self):
        from services.dedup.models import ScanTaskStatus

        return ScanTaskStatus(task_id="task-1", status="completed")

    async def get_results(self, task_id: str):
        assert task_id == "task-1"
        return [_group()]


@dataclass
class _BatchResult:
    failed_items: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def test_clean_file_logs_successful_single_file_operation(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _go() -> None:
        calls: list[dict[str, Any]] = []

        class CloudOps:
            async def delete_files_batch(self, file_ids: list[str], *, to_recycle: bool) -> _BatchResult:
                assert file_ids == ["clean-me"]
                assert to_recycle is True
                return _BatchResult()

        class OperationLogStore:
            async def log_operation(self, **kwargs: Any) -> object:
                calls.append(kwargs)
                return object()

        from services.dedup import bootstrap

        monkeypatch.setattr(bootstrap, "get_cloud115_file_ops", lambda: CloudOps())
        service = FileOpsService(task_store=_TaskStore())
        service._operation_log_store = OperationLogStore()

        result = await service.clean_file("clean-me", "trash")

        assert result.success is True
        assert len(calls) == 1
        call = calls[0]
        assert call["op_type"] == "trash"
        assert call["status"] == "success"
        assert [file.file_id for file in call["files"]] == ["clean-me"]
        assert call["files"][0].original_path == "/movies/clean-me.mkv"

    _run(_go())


def test_get_file_ops_service_injects_operation_log_store(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.dedup.services import file_ops as file_ops_module
    from services.dedup.stores import operation_log as operation_log_module

    operation_log_store = object()

    file_ops_module._file_ops_service = None
    monkeypatch.setattr(file_ops_module, "get_task_store", lambda: object())
    monkeypatch.setattr(file_ops_module, "get_scorer", lambda: object())
    monkeypatch.setattr(operation_log_module, "get_operation_log_store", lambda: operation_log_store)

    try:
        service = file_ops_module.get_file_ops_service()
        assert service._operation_log_store is operation_log_store
    finally:
        file_ops_module._file_ops_service = None


def test_clean_file_wraps_operation_log_write_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _go() -> None:
        class CloudOps:
            async def delete_files_batch(self, file_ids: list[str], *, to_recycle: bool) -> _BatchResult:  # noqa: ARG002
                return _BatchResult()

        class BrokenOperationLogStore:
            async def log_operation(self, **kwargs: Any) -> object:  # noqa: ARG002
                raise OSError("operation log db locked")

        from services.dedup import bootstrap

        monkeypatch.setattr(bootstrap, "get_cloud115_file_ops", lambda: CloudOps())
        service = FileOpsService(task_store=_TaskStore(), operation_log_store=BrokenOperationLogStore())

        with pytest.raises(OperationLogPersistenceError) as exc_info:
            await service.clean_file("clean-me", "trash")

        assert isinstance(exc_info.value.__cause__, OSError)

    _run(_go())
