from __future__ import annotations

import errno

import pytest

from services.dedup.cloud115_gateway import Cloud115Gateway
from services.dedup.integrations.cloud115_ops import BatchConfig, Cloud115FileOps


class _FalseCloud115Client:
    def __init__(self) -> None:
        self.move_calls: list[tuple[list[str], int]] = []
        self.delete_calls: list[tuple[list[str], bool]] = []

    async def list_files(self, cid: int = 0, offset: int = 0, limit: int = 1000) -> dict:
        return {"data": []}

    async def get_storage_info(self) -> dict:
        return {}

    async def move_files(self, file_ids: list[str], target_cid: int) -> bool:
        self.move_calls.append((list(file_ids), target_cid))
        return False

    async def delete_files(self, file_ids: list[str], to_recycle: bool = True) -> bool:
        self.delete_calls.append((list(file_ids), to_recycle))
        return False


class _MissingCloud115Client(_FalseCloud115Client):
    async def delete_files(self, file_ids: list[str], to_recycle: bool = True) -> bool:
        self.delete_calls.append((list(file_ids), to_recycle))
        raise OSError(errno.ENOENT, {"state": False, "errno": 20018, "error": "source file is gone"})


class _MissingTargetCloud115Client(_FalseCloud115Client):
    async def move_files(self, file_ids: list[str], target_cid: int) -> bool:
        self.move_calls.append((list(file_ids), target_cid))
        raise OSError(errno.ENOENT, {"state": False, "errno": 20009, "error": "parent directory is gone"})


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["move", "delete"])
async def test_cloud115_batch_operation_treats_false_return_as_failed(operation: str) -> None:
    client = _FalseCloud115Client()
    ops = Cloud115FileOps(
        client=client,
        config=BatchConfig(batch_size=10, max_concurrent=1, delay_between_batches=0),
    )

    if operation == "move":
        result = await ops.move_files_batch(["f1"], target_cid=123)
    else:
        result = await ops.delete_files_batch(["f1"], to_recycle=True)

    assert result.total_items == 1
    assert result.processed_items == 0
    assert result.failed_items == 1
    assert result.batches_completed == 0
    assert result.errors


@pytest.mark.asyncio
async def test_cloud115_batch_operation_preserves_structured_source_missing_code() -> None:
    ops = Cloud115FileOps(
        client=Cloud115Gateway(_MissingCloud115Client()),
        config=BatchConfig(batch_size=10, max_concurrent=1, delay_between_batches=0),
    )

    result = await ops.delete_files_batch(["f1"], to_recycle=True)

    assert result.failed_items == 1
    assert result.error_codes == ["REMOTE_SOURCE_NOT_FOUND"]


@pytest.mark.asyncio
async def test_cloud115_batch_operation_does_not_treat_missing_target_as_missing_source() -> None:
    ops = Cloud115FileOps(
        client=Cloud115Gateway(_MissingTargetCloud115Client()),
        config=BatchConfig(batch_size=10, max_concurrent=1, delay_between_batches=0),
    )

    result = await ops.move_files_batch(["f1"], target_cid=404)

    assert result.failed_items == 1
    assert result.error_codes == []


class _DirtyListClient(_FalseCloud115Client):
    async def list_files(self, cid: int = 0, offset: int = 0, limit: int = 1000) -> dict:
        return {"data": [{"fid": "f1", "n": "demo.mkv", "s": "not-a-number"}]}


@pytest.mark.asyncio
async def test_cloud115_list_files_batch_tolerates_non_numeric_size() -> None:
    ops = Cloud115FileOps(
        client=_DirtyListClient(),
        config=BatchConfig(batch_size=10, max_concurrent=1, delay_between_batches=0),
    )

    files, has_more = await ops.list_files_batch()

    assert has_more is False
    assert len(files) == 1
    assert files[0].file_id == "f1"
    assert files[0].size == 0


def test_cloud115_file_ops_extract_file_info_treats_false_string_is_dir_as_file() -> None:
    ops = Cloud115FileOps(client=_FalseCloud115Client())

    media_file = ops._extract_file_info({"fid": "file-1", "cid": "parent-1", "n": "README", "is_dir": "0"})

    assert media_file.is_directory is False
    assert media_file.file_id == "file-1"
