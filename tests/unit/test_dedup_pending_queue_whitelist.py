from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.dedup.models.media import MediaFile
from services.dedup.models.pending import PendingItem
from services.dedup.stores.pending_queue import PendingQueue, PendingQueueError


class _FailingWhitelist:
    async def add_file(self, file_id: str, path: str) -> None:  # noqa: ARG002
        raise RuntimeError("whitelist write failed")


class _CompensatingWhitelist:
    def __init__(self) -> None:
        self.added: list[tuple[str, str]] = []
        self.removed: list[str] = []

    async def add_file(self, file_id: str, path: str) -> SimpleNamespace:
        self.added.append((file_id, path))
        return SimpleNamespace(item_id="whitelist-1")

    async def remove(self, item_id: str) -> bool:
        self.removed.append(item_id)
        return True


class _Cursor:
    def __init__(self, row: dict | None = None) -> None:
        self._row = row

    async def fetchone(self) -> dict | None:
        return self._row


class _CommitFailingConnection:
    def __init__(self, item: PendingItem) -> None:
        self.closed = False
        self._row = {
            "item_id": item.item_id,
            "new_file_json": item.new_file.to_json(),
            "existing_files_json": "[]",
            "match_type": item.match_type,
            "similarity_score": item.similarity_score,
            "status": item.status,
            "created_at": item.created_at,
            "resolved_at": item.resolved_at,
            "resolved_action": item.resolved_action,
        }

    async def execute(self, sql: str, params: tuple = ()) -> _Cursor:  # noqa: ARG002
        if "SELECT * FROM pending_items" in sql:
            return _Cursor(self._row)
        return _Cursor()

    async def commit(self) -> None:
        raise OSError("pending commit failed")

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_reject_with_whitelist_failure_keeps_item_pending(tmp_path) -> None:
    db_path = tmp_path / "pending.db"
    queue = PendingQueue(str(db_path), whitelist_manager=_FailingWhitelist())
    item = PendingItem(
        item_id="item-1",
        new_file=MediaFile(
            file_id="file-1",
            path="/media/a.mkv",
            name="a.mkv",
            size=123,
        ),
        existing_files=[],
        match_type="sha1",
    )
    await queue.add(item)

    with pytest.raises(PendingQueueError, match="加入白名单失败"):
        await queue.reject("item-1", add_to_whitelist=True)

    loaded = await queue.get("item-1")
    assert loaded is not None
    assert loaded.status == "pending"
    assert loaded.resolved_action == ""
    assert loaded.resolved_at == ""


@pytest.mark.asyncio
async def test_reject_compensates_whitelist_when_pending_commit_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    whitelist = _CompensatingWhitelist()
    queue = PendingQueue("unused.db", whitelist_manager=whitelist)
    item = PendingItem(
        item_id="item-1",
        new_file=MediaFile(
            file_id="file-1",
            path="/media/a.mkv",
            name="a.mkv",
            size=123,
        ),
        existing_files=[],
        match_type="sha1",
    )
    conn = _CommitFailingConnection(item)

    async def _get_connection() -> _CommitFailingConnection:
        return conn

    monkeypatch.setattr(queue, "_get_connection", _get_connection)

    with pytest.raises(OSError, match="pending commit failed"):
        await queue.reject("item-1", add_to_whitelist=True)

    assert whitelist.added == [("file-1", "/media/a.mkv")]
    assert whitelist.removed == ["whitelist-1"]
    assert conn.closed is True
