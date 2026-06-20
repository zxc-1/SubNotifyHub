from __future__ import annotations

import pytest

from services.dedup.services.whitelist import WhitelistManager


@pytest.mark.asyncio
async def test_whitelist_manager_public_reads_return_isolated_snapshots() -> None:
    manager = WhitelistManager()

    created_file = await manager.add_file(
        file_id="file-1",
        path="/media/a.mkv",
        reason="original-file",
    )
    created_dir = await manager.add_directory(
        path="/media/protected",
        reason="original-dir",
    )

    created_file.path = "/tampered/file.mkv"
    created_file.reason = "mutated-by-caller"
    created_dir.path = "/tampered/dir/"
    created_dir.reason = "mutated-dir"

    file_snapshot = await manager.get_item(created_file.item_id)
    dir_snapshot = await manager.get_item(created_dir.item_id)

    assert file_snapshot is not None
    assert dir_snapshot is not None
    assert file_snapshot.path == "/media/a.mkv"
    assert file_snapshot.reason == "original-file"
    assert dir_snapshot.path == "/media/protected/"
    assert dir_snapshot.reason == "original-dir"

    listed = await manager.list_all()
    listed.items.clear()

    files = await manager.get_files()
    directories = await manager.get_directories()
    files[0].reason = "mutated-from-files"
    directories[0].path = "/tampered/from-directories/"

    fresh = await manager.list_all()
    assert [item.path for item in fresh.items if item.item_type == "file"] == ["/media/a.mkv"]
    assert [item.reason for item in fresh.items if item.item_type == "file"] == ["original-file"]
    assert [item.path for item in fresh.items if item.item_type == "directory"] == ["/media/protected/"]
    assert [item.reason for item in fresh.items if item.item_type == "directory"] == ["original-dir"]
