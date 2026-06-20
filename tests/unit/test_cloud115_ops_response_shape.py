from __future__ import annotations

from typing import Any

import pytest

from services.dedup.integrations.cloud115_ops import BatchConfig, Cloud115FileOps
from services.dedup.models.media import MediaFile


def test_cloud115_ops_extract_file_info_treats_string_false_is_dir_as_file() -> None:
    ops = Cloud115FileOps()

    file_info = ops._extract_file_info(
        {
            "fid": "file-1",
            "n": "movie.mkv",
            "path": "/library/movie.mkv",
            "is_dir": "false",
        }
    )

    assert file_info.is_directory is False


def test_cloud115_ops_extract_file_info_uses_path_basename_when_name_missing() -> None:
    ops = Cloud115FileOps()

    file_info = ops._extract_file_info(
        {
            "fid": "file-1",
            "path": "/library/movie.mkv",
            "is_dir": False,
        }
    )

    assert file_info.name == "movie.mkv"


def test_cloud115_ops_extract_file_info_defaults_invalid_size_to_zero() -> None:
    ops = Cloud115FileOps()

    file_info = ops._extract_file_info(
        {
            "fid": "file-1",
            "n": "movie.mkv",
            "s": "unknown",
            "is_dir": False,
        }
    )

    assert file_info.size == 0


@pytest.mark.asyncio
async def test_cloud115_ops_list_files_batch_extracts_each_item_once(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Client:
        async def list_files(self, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (cid, offset, limit) == (7, 0, 1000)
            return {"data": [{"fid": "file-1"}]}

    ops = Cloud115FileOps(client=_Client())
    calls: list[dict[str, Any]] = []

    def _fake_extract_file_info(item: dict[str, Any]) -> MediaFile:
        calls.append(item)
        return MediaFile(file_id="file-1", path="/library/movie.mkv", name="movie.mkv", size=1)

    monkeypatch.setattr(ops, "_extract_file_info", _fake_extract_file_info)

    files, has_more = await ops.list_files_batch(cid=7)

    assert [file.file_id for file in files] == ["file-1"]
    assert has_more is False
    assert calls == [{"fid": "file-1"}]


@pytest.mark.asyncio
async def test_cloud115_ops_list_files_batch_rejects_nested_non_list_items_payload() -> None:
    class _Client:
        async def list_files(self, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (cid, offset, limit) == (7, 0, 1000)
            return {"data": {"data": {"fid": "file-1"}}}

    ops = Cloud115FileOps(client=_Client())

    with pytest.raises(ValueError, match="Cloud115 list_files data"):
        await ops.list_files_batch(cid=7)


@pytest.mark.asyncio
async def test_cloud115_ops_list_files_batch_skips_non_object_items() -> None:
    class _Client:
        async def list_files(self, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (cid, offset, limit) == (7, 0, 1000)
            return {"data": ["invalid", {"fid": "file-1", "n": "movie.mkv", "is_dir": False}]}

    ops = Cloud115FileOps(client=_Client())

    files, has_more = await ops.list_files_batch(cid=7)

    assert [file.file_id for file in files] == ["file-1"]
    assert has_more is False


@pytest.mark.asyncio
async def test_cloud115_ops_list_all_files_skips_non_object_items() -> None:
    class _Client:
        async def list_files(self, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (cid, offset, limit) == (7, 0, 1000)
            return {"data": ["invalid", {"fid": "file-1", "n": "movie.mkv", "is_dir": False}]}

    ops = Cloud115FileOps(client=_Client())

    files = await ops.list_all_files(cid=7, recursive=False, video_only=True)

    assert [file.file_id for file in files] == ["file-1"]


@pytest.mark.asyncio
async def test_cloud115_ops_list_all_files_skips_directory_with_invalid_id() -> None:
    class _Client:
        async def list_files(self, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (cid, offset, limit) == (7, 0, 1000)
            return {
                "data": [
                    {"cid": "bad-dir", "n": "broken", "is_dir": True},
                    {"fid": "file-1", "n": "movie.mkv", "is_dir": False},
                ]
            }

    ops = Cloud115FileOps(client=_Client())

    files = await ops.list_all_files(cid=7, recursive=True, video_only=True)

    assert [file.file_id for file in files] == ["file-1"]


@pytest.mark.asyncio
async def test_cloud115_ops_list_files_batch_skips_files_without_file_id() -> None:
    class _Client:
        async def list_files(self, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (cid, offset, limit) == (7, 0, 1000)
            return {"data": [{"n": "movie.mkv", "path": "/library/movie.mkv", "is_dir": False}]}

    ops = Cloud115FileOps(client=_Client())

    files, has_more = await ops.list_files_batch(cid=7)

    assert files == []
    assert has_more is False


@pytest.mark.asyncio
async def test_cloud115_ops_list_all_files_skips_files_without_file_id() -> None:
    class _Client:
        async def list_files(self, cid: int, offset: int, limit: int) -> dict[str, Any]:
            assert (cid, offset, limit) == (7, 0, 1000)
            return {"data": [{"n": "movie.mkv", "path": "/library/movie.mkv", "is_dir": False}]}

    ops = Cloud115FileOps(client=_Client())

    files = await ops.list_all_files(cid=7, recursive=False, video_only=True)

    assert files == []


@pytest.mark.asyncio
async def test_cloud115_ops_move_files_batch_counts_false_result_as_failed() -> None:
    class _Client:
        async def move_files(self, file_ids: list[str], target_cid: int) -> bool:
            assert file_ids == ["file-1", "file-2"]
            assert target_cid == 9
            return False

    ops = Cloud115FileOps(client=_Client(), config=BatchConfig(batch_size=10, delay_between_batches=0))

    result = await ops.move_files_batch(["file-1", "file-2"], target_cid=9)

    assert result.processed_items == 0
    assert result.failed_items == 2
    assert result.batches_completed == 0
    assert result.errors == ["Batch 0 returned false"]


@pytest.mark.asyncio
async def test_cloud115_ops_list_files_batch_rejects_top_level_non_object_payload() -> None:
    class _Client:
        async def list_files(self, cid: int, offset: int, limit: int) -> list[str]:
            assert (cid, offset, limit) == (7, 0, 1000)
            return ["not", "object"]

    ops = Cloud115FileOps(client=_Client())

    with pytest.raises(ValueError, match="Cloud115 list_files response must be an object"):
        await ops.list_files_batch(cid=7)


@pytest.mark.asyncio
async def test_cloud115_ops_move_files_batch_counts_none_result_as_failed() -> None:
    class _Client:
        async def move_files(self, file_ids: list[str], target_cid: int) -> None:
            assert file_ids == ["file-1", "file-2"]
            assert target_cid == 9
            return None

    ops = Cloud115FileOps(client=_Client(), config=BatchConfig(batch_size=10, delay_between_batches=0))

    result = await ops.move_files_batch(["file-1", "file-2"], target_cid=9)

    assert result.processed_items == 0
    assert result.failed_items == 2
    assert result.batches_completed == 0
    assert result.errors == ["Batch 0 returned non-true result"]


@pytest.mark.asyncio
async def test_cloud115_ops_move_file_normalizes_none_result_to_false() -> None:
    class _Client:
        async def move_files(self, file_ids: list[str], target_cid: int) -> None:
            assert file_ids == ["file-1"]
            assert target_cid == 9
            return None

    ops = Cloud115FileOps(client=_Client())

    assert await ops.move_file("file-1", target_cid=9) is False


@pytest.mark.asyncio
async def test_cloud115_ops_delete_file_normalizes_none_result_to_false() -> None:
    class _Client:
        async def delete_files(self, file_ids: list[str], to_recycle: bool) -> None:
            assert file_ids == ["file-1"]
            assert to_recycle is True
            return None

    ops = Cloud115FileOps(client=_Client())

    assert await ops.delete_file("file-1", to_recycle=True) is False
