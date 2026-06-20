from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.responses import JSONResponse
from starlette.routing import Match

import services.dedup as dedup_module
from services.dedup.api import router as dedup_router
from services.dedup.api.history import delete_scan_history, get_scan_history, load_scan_history


class _Request:
    pass


def test_scan_history_list_route_is_not_shadowed_by_scan_task_route() -> None:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/dedup/scan/history",
        "root_path": "",
        "scheme": "http",
        "query_string": b"",
        "headers": [],
    }

    for route in dedup_router.routes:
        match, child_scope = route.matches(scope)
        if match is Match.FULL:
            endpoint = route.endpoint
            assert endpoint.__module__ == "services.dedup.api.history"
            assert endpoint.__name__ == "get_scan_history"
            assert child_scope.get("path_params") == {}
            break
    else:
        raise AssertionError("GET /api/dedup/scan/history did not match any route")


@pytest.mark.asyncio
async def test_get_scan_history_returns_stable_load_failed_when_store_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Store:
        async def list_history(self, *, page: int, page_size: int, status: str | None) -> tuple[list[Any], int]:  # noqa: ARG002
            raise OSError("scan history db locked")

    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: Store())

    response = await get_scan_history(_Request(), page=1, page_size=20, status=None, user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.history.load_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw_status", "expected_status"),
    [
        ("   ", None),
        ("completed ", "completed"),
        ("Completed", "completed"),
    ],
)
async def test_get_scan_history_normalizes_status_filter_before_store_access(
    monkeypatch: pytest.MonkeyPatch,
    raw_status: str,
    expected_status: str | None,
) -> None:
    calls: list[str | None] = []

    class Store:
        async def list_history(self, *, page: int, page_size: int, status: str | None) -> tuple[list[Any], int]:  # noqa: ARG002
            calls.append(status)
            return [], 0

    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: Store())

    response = await get_scan_history(_Request(), page=1, page_size=20, status=raw_status, user="admin")

    assert isinstance(response, dict)
    assert response["success"] is True
    assert calls == [expected_status]


@pytest.mark.asyncio
async def test_get_scan_history_rejects_unknown_status_before_store_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str | None] = []

    class Store:
        async def list_history(self, *, page: int, page_size: int, status: str | None) -> tuple[list[Any], int]:  # noqa: ARG002
            calls.append(status)
            return [], 0

    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: Store())

    response = await get_scan_history(_Request(), page=1, page_size=20, status="garbage", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.history.invalid_status"
    assert calls == []


@pytest.mark.asyncio
async def test_load_scan_history_returns_stable_load_failed_when_store_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Store:
        async def load(self, task_id: str) -> Any:  # noqa: ARG002
            raise OSError("scan history db locked")

    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: Store())

    response = await load_scan_history(_Request(), task_id="task-1", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.history.load_failed"


@pytest.mark.asyncio
async def test_load_scan_history_rejects_blank_task_id_before_store_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    class Store:
        async def load(self, task_id: str) -> Any:
            calls.append(task_id)
            return None

    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: Store())

    response = await load_scan_history(_Request(), task_id="   ", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.history.invalid_task_id"
    assert calls == []


@pytest.mark.asyncio
async def test_load_scan_history_strips_task_id_before_store_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    class Store:
        async def load(self, task_id: str) -> Any:
            calls.append(task_id)
            return None

    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: Store())

    response = await load_scan_history(_Request(), task_id=" task-1 ", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.history.not_found"
    assert calls == ["task-1"]


@pytest.mark.asyncio
async def test_delete_scan_history_returns_stable_persist_failed_when_store_delete_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Store:
        async def delete(self, task_id: str) -> bool:  # noqa: ARG002
            raise OSError("scan history db locked")

    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: Store())

    response = await delete_scan_history(_Request(), task_id="task-1", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.history.persist_failed"


@pytest.mark.asyncio
async def test_delete_scan_history_rejects_blank_task_id_before_store_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    class Store:
        async def delete(self, task_id: str) -> bool:
            calls.append(task_id)
            return False

    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: Store())

    response = await delete_scan_history(_Request(), task_id="   ", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.history.invalid_task_id"
    assert calls == []


@pytest.mark.asyncio
async def test_delete_scan_history_strips_task_id_before_store_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    class Store:
        async def delete(self, task_id: str) -> bool:
            calls.append(task_id)
            return False

    monkeypatch.setattr(dedup_module, "get_scan_store", lambda: Store())

    response = await delete_scan_history(_Request(), task_id=" task-1 ", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.history.not_found"
    assert calls == ["task-1"]
