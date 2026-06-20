from __future__ import annotations

import asyncio
from typing import Any

import pytest

from services.dedup.models import CleanRequest, MediaFile
from services.dedup.services.cleaner import Cleaner


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _media_file(file_id: str, *, path: str, size: int) -> MediaFile:
    return MediaFile(
        file_id=file_id,
        path=path,
        name=path.rsplit("/", 1)[-1],
        size=size,
    )


def test_clean_files_logs_successful_mutations_only_for_partial_execute() -> None:
    async def _go() -> None:
        calls: list[dict[str, Any]] = []

        class CloudOps:
            async def delete_file(self, file_id: str, *, to_recycle: bool) -> bool:
                assert to_recycle is True
                return file_id == "file-ok"

        class OperationLogStore:
            async def log_operation(self, **kwargs: Any) -> object:
                calls.append(kwargs)
                return object()

        cleaner = Cleaner(cloud115_ops=CloudOps())
        cleaner._operation_log_store = OperationLogStore()
        cleaner.set_file_cache(
            [
                _media_file("file-ok", path="/movies/ok.mkv", size=100),
                _media_file("file-fail", path="/movies/fail.mkv", size=200),
            ]
        )

        result = await cleaner.clean_files(CleanRequest(file_ids=["file-ok", "file-fail"], action="trash"))

        assert result.success_count == 1
        assert result.failed_count == 1
        assert len(calls) == 1
        call = calls[0]
        assert call["op_type"] == "trash"
        assert call["status"] == "partial"
        assert "failed=1" in call["error_message"]
        assert [file.file_id for file in call["files"]] == ["file-ok"]
        assert call["files"][0].original_path == "/movies/ok.mkv"

    _run(_go())


def test_create_cleaner_with_client_injects_operation_log_store(monkeypatch) -> None:
    from services.dedup import bootstrap
    from services.dedup.stores import operation_log as operation_log_module

    operation_log_store = object()

    monkeypatch.setattr(bootstrap, "get_cloud115_file_ops", lambda: object())
    monkeypatch.setattr(operation_log_module, "get_operation_log_store", lambda: operation_log_store)

    cleaner = bootstrap.create_cleaner_with_client()

    assert cleaner._operation_log_store is operation_log_store


def test_clean_files_wraps_operation_log_write_failure() -> None:
    async def _go() -> None:
        class CloudOps:
            async def delete_file(self, file_id: str, *, to_recycle: bool) -> bool:  # noqa: ARG002
                return True

        class BrokenOperationLogStore:
            async def log_operation(self, **kwargs: Any) -> object:  # noqa: ARG002
                raise OSError("operation log db locked")

        cleaner = Cleaner(cloud115_ops=CloudOps(), operation_log_store=BrokenOperationLogStore())
        cleaner.set_file_cache([_media_file("file-ok", path="/movies/ok.mkv", size=100)])

        with pytest.raises(RuntimeError, match="operation log was not persisted") as exc_info:
            await cleaner.clean_files(CleanRequest(file_ids=["file-ok"], action="trash"))

        assert isinstance(exc_info.value.__cause__, OSError)

    _run(_go())
