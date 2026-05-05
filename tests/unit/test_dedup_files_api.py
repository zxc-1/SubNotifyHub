from __future__ import annotations

from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


@pytest.fixture()
def seen_whitelist_call(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    class _FileOps:
        async def add_to_whitelist(self, file_id: str, task_id: str | None = None) -> bool:
            seen["file_id"] = file_id
            seen["task_id"] = task_id
            return True

    monkeypatch.setattr(dedup_module, "get_file_ops_service", lambda: _FileOps())
    return seen


def test_single_file_whitelist_passes_query_task_id_to_service(seen_whitelist_call: dict[str, Any]) -> None:
    with _make_client() as client:
        response = client.post("/admin/api/dedup/files/file-1/whitelist?task_id=task-query")

    assert response.status_code == 200
    assert seen_whitelist_call == {"file_id": "file-1", "task_id": "task-query"}


def test_single_file_whitelist_accepts_legacy_body_task_id(seen_whitelist_call: dict[str, Any]) -> None:
    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/files/file-1/whitelist",
            json={"task_id": "task-body"},
        )

    assert response.status_code == 200
    assert seen_whitelist_call == {"file_id": "file-1", "task_id": "task-body"}


def test_single_file_whitelist_prefers_query_task_id_over_body(seen_whitelist_call: dict[str, Any]) -> None:
    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/files/file-1/whitelist?task_id=task-query",
            json={"task_id": "task-body"},
        )

    assert response.status_code == 200
    assert seen_whitelist_call == {"file_id": "file-1", "task_id": "task-query"}
