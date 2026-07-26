from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.netdisk_rapid.errors import NetdiskRapidError


class NotFoundFacade:
    async def delete_task(self, task_id: str):
        raise NetdiskRapidError("TASK_NOT_FOUND", f"task not found: {task_id}")

    async def retry_task(self, task_id: str):
        raise NetdiskRapidError("TASK_NOT_FOUND", f"task not found: {task_id}")

    async def cancel_task(self, task_id: str):
        raise NetdiskRapidError("TASK_NOT_FOUND", f"task not found: {task_id}")

    async def retry_batch(self, batch_id: str):
        raise NetdiskRapidError("BATCH_NOT_FOUND", f"batch not found: {batch_id}")

    async def cancel_batch(self, batch_id: str):
        raise NetdiskRapidError("BATCH_NOT_FOUND", f"batch not found: {batch_id}")


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    app.state.netdisk_rapid = SimpleNamespace(facade=NotFoundFacade())
    return TestClient(app)


def test_retry_task_not_found_returns_404() -> None:
    with _client() as client:
        resp = client.post("/api/netdisk-rapid/tasks/missing/retry")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "TASK_NOT_FOUND"


def test_cancel_task_not_found_returns_404() -> None:
    with _client() as client:
        resp = client.post("/api/netdisk-rapid/tasks/missing/cancel")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "TASK_NOT_FOUND"


def test_delete_task_not_found_returns_404() -> None:
    with _client() as client:
        resp = client.delete("/api/netdisk-rapid/tasks/missing")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "TASK_NOT_FOUND"


def test_retry_batch_not_found_returns_404() -> None:
    with _client() as client:
        resp = client.post("/api/netdisk-rapid/batches/missing/retry")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "BATCH_NOT_FOUND"


def test_cancel_batch_not_found_returns_404() -> None:
    with _client() as client:
        resp = client.post("/api/netdisk-rapid/batches/missing/cancel")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "BATCH_NOT_FOUND"
