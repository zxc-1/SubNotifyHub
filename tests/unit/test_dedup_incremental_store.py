from __future__ import annotations

import pytest

from services.dedup.stores.incremental_store import IncrementalStore


@pytest.mark.asyncio
async def test_get_scan_state_returns_an_isolated_snapshot(tmp_path) -> None:
    store = IncrementalStore(storage_path=str(tmp_path / "incremental.json"))
    files = [
        {
            "file_id": "file-1",
            "path": "/media/a.mkv",
            "size": 100,
            "sha1": "sha1-a",
            "mtime": "2026-06-18T10:00:00",
        }
    ]

    await store.update_scan_state("all", "task-1", files)
    snapshot = await store.get_scan_state("all")

    assert snapshot is not None
    snapshot.last_scan_time = "mutated"
    snapshot.file_states["file-1"].path = "/tampered/path.mkv"
    snapshot.file_states["file-1"].status = "deleted"

    fresh = await store.get_scan_state("all")
    assert fresh is not None
    assert fresh.last_scan_time != "mutated"
    assert fresh.file_states["file-1"].path == "/media/a.mkv"
    assert fresh.file_states["file-1"].status == "existing"
