from __future__ import annotations

from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models.operation import OperationFile, OperationLogEntry, UndoResult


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
