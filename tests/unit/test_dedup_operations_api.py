from __future__ import annotations

from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models.operation import UndoResult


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
    assert payload["error"]["code"] == "UNDO_FAILED"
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
