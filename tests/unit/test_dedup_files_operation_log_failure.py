from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.services.errors import OperationLogPersistenceError


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


def test_clean_single_file_returns_stable_error_when_operation_log_write_fails(monkeypatch) -> None:
    class FileOps:
        async def clean_file(self, file_id: str, action: str, target_dir: Any, task_id: Any):  # noqa: ARG002
            raise OperationLogPersistenceError("operation log was not persisted")

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: FileOps())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "trash"})

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.files.operation_log_failed"
    assert "操作日志未保存" in payload["error"]["message"]
