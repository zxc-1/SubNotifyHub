from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router


class _RecordingFacade:
    def __init__(self) -> None:
        self.calls: list[str | tuple[str, ...] | None] = []
        self.orders: list[str] = []
        self.count_calls = 0

    async def list_task_page(self, *, limit: int, cursor: str | None, status: str | tuple[str, ...] | None, order: str = "asc"):
        self.calls.append(status)
        self.orders.append(order)
        return (), None

    async def count_tasks_by_status(self) -> dict[str, int]:
        self.count_calls += 1
        return {}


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


@pytest.mark.parametrize("query", ["order=sideways", "order=DESC", "status=success,bogus", "status=success,", "status=,"])
def test_list_tasks_rejects_invalid_order_or_any_invalid_status_value(query: str) -> None:
    facade = _RecordingFacade()
    with _client(facade=facade) as client:
        resp = client.get(f"/api/netdisk-rapid/tasks?{query}")

    assert resp.status_code == 400
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    # 非法 order / status 不应触达 store 层（列表与计数都不查）。
    assert facade.calls == []
    assert facade.count_calls == 0


def test_list_tasks_forwards_multi_status_and_order_to_facade() -> None:
    facade = _RecordingFacade()
    with _client(facade=facade) as client:
        resp = client.get("/api/netdisk-rapid/tasks?status=success,cleaned&order=desc")

    assert resp.status_code == 200
    assert facade.calls == [("success", "cleaned")]
    assert facade.orders == ["desc"]
    assert facade.count_calls == 1
