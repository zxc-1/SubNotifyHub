from __future__ import annotations

from datetime import datetime, timezone

from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
import services.dedup.stores.operation_log as operation_log_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models.operation import OperationFile, OperationLogEntry, UndoResult
from services.dedup.stores.operation_log import OperationLogStore


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


def test_undo_operation_api_returns_error_envelope_when_store_undo_fails(monkeypatch) -> None:
    class _Store:
        async def undo_operation(self, op_id: str) -> UndoResult:
            return UndoResult(
                op_id=op_id,
                success=False,
                restored_count=0,
                failed_count=1,
                error_message="部分文件恢复失败: 1/1",
            )

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/operations/op-1/undo")

    assert response.status_code == 409
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.operations.undo_failed"
    assert "部分文件恢复失败" in payload["error"]["message"]


def test_undo_operation_api_returns_stable_error_when_store_raises(monkeypatch) -> None:
    class _Store:
        async def undo_operation(self, op_id: str):  # noqa: ARG002
            raise OSError("operation log db locked")

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/operations/op-1/undo")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.operations.undo_failed"


def test_undo_operation_api_returns_conflict_envelope_when_already_undone(monkeypatch) -> None:
    class _Store:
        async def undo_operation(self, op_id: str) -> UndoResult:
            return UndoResult(
                op_id=op_id,
                success=False,
                restored_count=0,
                failed_count=0,
                error_code="already_undone",
                error_message="操作已被撤销",
            )

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/operations/op-1/undo")

    assert response.status_code == 409
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.operations.already_undone"
    assert "已被撤销" in payload["error"]["message"]


def test_undo_operation_api_returns_conflict_envelope_when_not_undoable(monkeypatch) -> None:
    class _Store:
        async def undo_operation(self, op_id: str) -> UndoResult:
            return UndoResult(
                op_id=op_id,
                success=False,
                restored_count=0,
                failed_count=0,
                error_code="not_undoable",
                error_message="操作类型 delete 不支持撤销",
            )

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/operations/op-1/undo")

    assert response.status_code == 409
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.operations.not_undoable"
    assert "不支持撤销" in payload["error"]["message"]


def test_undo_operation_api_keeps_success_envelope_when_store_undo_succeeds(monkeypatch) -> None:
    class _Store:
        async def undo_operation(self, op_id: str) -> UndoResult:
            return UndoResult(
                op_id=op_id,
                success=True,
                restored_count=2,
                failed_count=0,
                error_message="",
            )

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/operations/op-1/undo")

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["success"] is True
    assert payload["data"]["restored_count"] == 2


def test_get_operation_logs_rejects_unknown_op_type(monkeypatch) -> None:
    store_called = False

    class _Store:
        async def get_logs(self, *, page: int, page_size: int, op_type: str | None):  # noqa: ARG002
            nonlocal store_called
            store_called = True
            return [], 0

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/operations?op_type=bogus")

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.operations.invalid_op_type"
    assert store_called is False


def test_get_operation_logs_treats_blank_op_type_as_no_filter(monkeypatch) -> None:
    seen: dict[str, str | None] = {}

    class _Store:
        async def get_logs(self, *, page: int, page_size: int, op_type: str | None):  # noqa: ARG002
            seen["op_type"] = op_type
            return [], 0

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/operations?op_type=%20%20")

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert seen == {"op_type": None}


def test_get_operation_logs_returns_stable_load_failed_when_store_read_raises(monkeypatch) -> None:
    class _Store:
        async def get_logs(self, *, page: int, page_size: int, op_type: str | None):  # noqa: ARG002
            raise OSError("operation log db locked")

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/operations")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.operations.logs_load_failed"


def test_get_operation_detail_returns_404_envelope_when_missing(monkeypatch) -> None:
    """``GET /operations/{op_id}`` 找不到时返回 ``dedup.operations.not_found``。"""

    class _Store:
        async def get_log(self, op_id: str):
            return None

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/operations/does-not-exist")

    assert response.status_code == 404
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.operations.not_found"


def test_get_operation_detail_returns_stable_load_failed_when_store_read_raises(monkeypatch) -> None:
    class _Store:
        async def get_log(self, op_id: str):  # noqa: ARG002
            raise OSError("operation log db locked")

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/operations/op-1")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.operations.logs_load_failed"


def test_get_operation_detail_strips_op_id_before_store_access(monkeypatch) -> None:
    seen: dict[str, str] = {}

    class _Store:
        async def get_log(self, op_id: str):
            seen["op_id"] = op_id
            return None

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/operations/%20op-1%20")

    assert response.status_code == 404
    payload = response.json()
    assert payload["error"]["code"] == "dedup.operations.not_found"
    assert seen == {"op_id": "op-1"}


def test_get_operation_detail_rejects_blank_op_id_before_store_access(monkeypatch) -> None:
    store_called = False

    class _Store:
        async def get_log(self, op_id: str):  # noqa: ARG002
            nonlocal store_called
            store_called = True
            return None

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/operations/%20")

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.operations.invalid_op_id"
    assert store_called is False


def test_get_operation_detail_returns_success_envelope_with_files_payload(monkeypatch) -> None:
    """``GET /operations/{op_id}`` 命中时 ``files[]`` 能正确序列化 (Finding 8 回归守护)。

    之前 handler 里访问 ``f.status`` 会 AttributeError — ``OperationFile`` dataclass
    没有 ``status`` 字段。本测试确认 handler 不会崩且返回声明的 schema 字段。
    """

    entry = OperationLogEntry(
        op_id="op-detail-1",
        op_type="move",
        files=[
            OperationFile(
                file_id="f-1",
                path="/srv/a.mkv",
                name="a.mkv",
                size=42,
                original_path="/srv/a.mkv",
                target_path="/srv/trash/a.mkv",
            ),
        ],
        total_size=42,
        file_count=1,
        status="success",
        can_undo=True,
        created_at="2026-05-05T00:00:00+00:00",
    )

    class _Store:
        async def get_log(self, op_id: str):
            assert op_id == "op-detail-1"
            return entry

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/operations/op-detail-1")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["success"] is True
    data = payload["data"]
    assert data["op_id"] == "op-detail-1"
    assert data["op_type"] == "move"
    assert data["status"] == "success"  # log-level status, 不是 file-level
    assert data["file_count"] == 1
    assert len(data["files"]) == 1
    file_item = data["files"][0]
    # 确认 file item 合同: 只包含 OperationFile 实际有的字段 (5 字段)
    assert file_item == {
        "file_id": "f-1",
        "original_path": "/srv/a.mkv",
        "target_path": "/srv/trash/a.mkv",
        "size": 42,
    }, f"unexpected file item shape: {file_item}"


def test_undo_operation_strips_op_id_before_store_access(monkeypatch) -> None:
    seen: dict[str, str] = {}

    class _Store:
        async def undo_operation(self, op_id: str) -> UndoResult:
            seen["op_id"] = op_id
            return UndoResult(
                op_id=op_id,
                success=True,
                restored_count=1,
                failed_count=0,
                error_message="",
            )

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/operations/%20op-1%20/undo")

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["op_id"] == "op-1"
    assert seen == {"op_id": "op-1"}


def test_undo_operation_rejects_blank_op_id_before_store_access(monkeypatch) -> None:
    store_called = False

    class _Store:
        async def undo_operation(self, op_id: str):  # noqa: ARG002
            nonlocal store_called
            store_called = True
            return None

    monkeypatch.setattr(dedup_module, "get_operation_log_store", lambda: _Store())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/operations/%20/undo")

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.operations.invalid_op_id"
    assert store_called is False


def test_operation_log_store_get_logs_orders_by_normalized_utc_not_lexicographic_string(tmp_path) -> None:
    db_path = tmp_path / "operations.db"
    store = OperationLogStore(db_path=str(db_path))

    import asyncio

    async def _run() -> None:
        first = await store.log_operation(
            op_type="trash",
            files=[OperationFile(file_id="f1", path="/a", name="a", original_path="/a", target_path="/trash/a", size=1)],
        )
        second = await store.log_operation(
            op_type="trash",
            files=[OperationFile(file_id="f2", path="/b", name="b", original_path="/b", target_path="/trash/b", size=1)],
        )

        async with store._connection() as conn:  # noqa: SLF001
            await conn.execute("UPDATE operation_logs SET created_at = ? WHERE op_id = ?", ("2026-01-01T00:30:00+08:00", first.op_id))
            await conn.execute("UPDATE operation_logs SET created_at = ? WHERE op_id = ?", ("2025-12-31T17:00:00+00:00", second.op_id))
            await conn.commit()

        logs, total = await store.get_logs(page=1, page_size=20)

        assert total == 2
        assert [entry.op_id for entry in logs] == [second.op_id, first.op_id]

    asyncio.run(_run())


def test_operation_log_store_cleanup_old_logs_uses_normalized_utc_cutoff(monkeypatch, tmp_path) -> None:
    db_path = tmp_path / "operations.db"
    store = OperationLogStore(db_path=str(db_path))

    import asyncio

    async def _run() -> None:
        old_local = await store.log_operation(
            op_type="trash",
            files=[OperationFile(file_id="f1", path="/a", name="a", original_path="/a", target_path="/trash/a", size=1)],
        )
        newer_utc = await store.log_operation(
            op_type="trash",
            files=[OperationFile(file_id="f2", path="/b", name="b", original_path="/b", target_path="/trash/b", size=1)],
        )

        async with store._connection() as conn:  # noqa: SLF001
            await conn.execute("UPDATE operation_logs SET created_at = ? WHERE op_id = ?", ("2026-01-01T00:30:00+08:00", old_local.op_id))
            await conn.execute("UPDATE operation_logs SET created_at = ? WHERE op_id = ?", ("2025-12-31T17:00:00+00:00", newer_utc.op_id))
            await conn.commit()

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                current = datetime(2025, 12, 31, 16, 45, tzinfo=timezone.utc)
                return current if tz is not None else current.replace(tzinfo=None)

        monkeypatch.setattr(operation_log_module, "datetime", FixedDateTime)

        deleted = await store.cleanup_old_logs(days=0)
        logs, total = await store.get_logs(page=1, page_size=20)

        assert deleted == 1
        assert total == 1
        assert [entry.op_id for entry in logs] == [newer_utc.op_id]

    asyncio.run(_run())


def test_operation_log_store_get_logs_filters_start_date_by_normalized_utc(tmp_path) -> None:
    db_path = tmp_path / "operations.db"
    store = OperationLogStore(db_path=str(db_path))

    import asyncio

    async def _run() -> None:
        old_local = await store.log_operation(
            op_type="trash",
            files=[OperationFile(file_id="f1", path="/a", name="a", original_path="/a", target_path="/trash/a", size=1)],
        )
        newer_utc = await store.log_operation(
            op_type="trash",
            files=[OperationFile(file_id="f2", path="/b", name="b", original_path="/b", target_path="/trash/b", size=1)],
        )

        async with store._connection() as conn:  # noqa: SLF001
            await conn.execute("UPDATE operation_logs SET created_at = ? WHERE op_id = ?", ("2026-01-01T00:30:00+08:00", old_local.op_id))
            await conn.execute("UPDATE operation_logs SET created_at = ? WHERE op_id = ?", ("2025-12-31T17:00:00+00:00", newer_utc.op_id))
            await conn.commit()

        logs, total = await store.get_logs(
            page=1,
            page_size=20,
            start_date="2025-12-31T16:45:00+00:00",
        )

        assert total == 1
        assert [entry.op_id for entry in logs] == [newer_utc.op_id]

    asyncio.run(_run())


def test_operation_log_store_get_logs_filters_end_date_by_normalized_utc(tmp_path) -> None:
    db_path = tmp_path / "operations.db"
    store = OperationLogStore(db_path=str(db_path))

    import asyncio

    async def _run() -> None:
        old_local = await store.log_operation(
            op_type="trash",
            files=[OperationFile(file_id="f1", path="/a", name="a", original_path="/a", target_path="/trash/a", size=1)],
        )
        newer_utc = await store.log_operation(
            op_type="trash",
            files=[OperationFile(file_id="f2", path="/b", name="b", original_path="/b", target_path="/trash/b", size=1)],
        )

        async with store._connection() as conn:  # noqa: SLF001
            await conn.execute("UPDATE operation_logs SET created_at = ? WHERE op_id = ?", ("2026-01-01T00:30:00+08:00", old_local.op_id))
            await conn.execute("UPDATE operation_logs SET created_at = ? WHERE op_id = ?", ("2025-12-31T17:00:00+00:00", newer_utc.op_id))
            await conn.commit()

        logs, total = await store.get_logs(
            page=1,
            page_size=20,
            end_date="2025-12-31T16:45:00+00:00",
        )

        assert total == 1
        assert [entry.op_id for entry in logs] == [old_local.op_id]

    asyncio.run(_run())
