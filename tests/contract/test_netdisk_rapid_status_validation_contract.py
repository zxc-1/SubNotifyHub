from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router


class _RecordingFacade:
    def __init__(self) -> None:
        self.calls: list[str | None] = []

    async def list_task_page(self, *, limit: int, cursor: str | None, status: str | None):
        self.calls.append(status)
        return (), None


def _client(*, facade: object) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "admin"
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    app.state.netdisk_rapid = SimpleNamespace(facade=facade)
    return TestClient(app)


def test_list_tasks_rejects_unknown_status_with_validation_error() -> None:
    facade = _RecordingFacade()
    with _client(facade=facade) as client:
        resp = client.get("/api/netdisk-rapid/tasks?status=bogus")

    assert resp.status_code == 400
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    # 非法 status 不应触达 store 层。
    assert facade.calls == []


def test_list_tasks_accepts_known_status() -> None:
    facade = _RecordingFacade()
    with _client(facade=facade) as client:
        resp = client.get("/api/netdisk-rapid/tasks?status=success")

    assert resp.status_code == 200
    assert facade.calls == ["success"]


def test_list_tasks_accepts_absent_status() -> None:
    facade = _RecordingFacade()
    with _client(facade=facade) as client:
        resp = client.get("/api/netdisk-rapid/tasks")

    assert resp.status_code == 200
    assert facade.calls == [None]
