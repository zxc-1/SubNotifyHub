from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.api.pending import (
    approve_pending_item,
    batch_approve_pending,
    batch_reject_pending,
    reject_pending_item,
)
from services.dedup.api.pending import (
    get_pending_queue as get_pending_queue_items,
)
from services.dedup.stores.pending_queue import PendingQueueError


class _Request:
    def __init__(self, body: dict[str, Any]) -> None:
        self._body = body

    async def body(self) -> bytes:
        return json.dumps(self._body).encode("utf-8")

    async def json(self) -> dict[str, Any]:
        return dict(self._body)


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


@pytest.mark.asyncio
async def test_pending_reject_parses_string_false_add_to_whitelist(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, Any, Any]] = []

    class Queue:
        async def reject(self, item_id: str, add_to_whitelist: bool) -> Any:
            calls.append(("reject", item_id, add_to_whitelist))
            return SimpleNamespace(
                item_id=item_id,
                status="rejected",
                resolved_action="reject",
                resolved_at="2026-06-09T00:00:00+00:00",
            )

        async def batch_reject(self, item_ids: list[str], add_to_whitelist: bool) -> dict[str, Any]:
            calls.append(("batch_reject", item_ids, add_to_whitelist))
            return {"total": len(item_ids), "success_count": len(item_ids), "failed_count": 0, "failed_ids": []}

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    single_response = await reject_pending_item(
        _Request({"add_to_whitelist": "false"}),
        item_id="item-1",
        user="admin",
    )
    batch_response = await batch_reject_pending(
        _Request({"item_ids": ["item-2"], "add_to_whitelist": "false"}),
        user="admin",
    )

    assert single_response["success"] is True
    assert batch_response["success"] is True
    assert calls == [
        ("reject", "item-1", False),
        ("batch_reject", ["item-2"], False),
    ]


@pytest.mark.asyncio
async def test_pending_reject_maps_whitelist_failure_to_service_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Queue:
        async def reject(self, item_id: str, add_to_whitelist: bool) -> Any:  # noqa: ARG002
            raise PendingQueueError("加入白名单失败：白名单管理器未配置")

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    response = await reject_pending_item(
        _Request({"add_to_whitelist": True}),
        item_id="item-1",
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 503
    body = json.loads(response.body.decode("utf-8"))
    assert body["error"]["code"] == "dedup.pending.whitelist_failed"
    assert "加入白名单失败" in body["error"]["message"]


@pytest.mark.asyncio
async def test_pending_batch_reject_maps_whitelist_failure_to_service_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Queue:
        async def batch_reject(self, item_ids: list[str], add_to_whitelist: bool) -> Any:  # noqa: ARG002
            raise PendingQueueError("加入白名单失败：白名单管理器未配置")

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    response = await batch_reject_pending(
        _Request({"item_ids": ["item-1"], "add_to_whitelist": True}),
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 503
    body = json.loads(response.body.decode("utf-8"))
    assert body["error"]["code"] == "dedup.pending.whitelist_failed"
    assert "加入白名单失败" in body["error"]["message"]


@pytest.mark.asyncio
async def test_pending_list_persist_failure_returns_stable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Queue:
        async def list_pending(self, *, page: int, page_size: int, status: str | None) -> Any:  # noqa: ARG002
            raise OSError("database is locked")

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    response = await get_pending_queue_items(_Request({}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 503
    body = json.loads(response.body.decode("utf-8"))
    assert body["success"] is False
    assert body["error"]["code"] == "dedup.pending.persist_failed"


@pytest.mark.asyncio
async def test_pending_list_rejects_unknown_status_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int, str | None]] = []

    class Queue:
        async def list_pending(self, *, page: int, page_size: int, status: str | None) -> Any:
            calls.append((page, page_size, status))
            return [], 0

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    response = await get_pending_queue_items(_Request({}), page=1, page_size=20, status="archived", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    body = json.loads(response.body.decode("utf-8"))
    assert body["success"] is False
    assert body["error"]["code"] == "dedup.pending.invalid_status"
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("item_ids", ["item-9", [123], ["   "]])
async def test_pending_batch_actions_reject_invalid_item_ids(
    monkeypatch: pytest.MonkeyPatch,
    item_ids: Any,
) -> None:
    calls: list[tuple[str, Any]] = []

    class Queue:
        async def batch_approve(self, ids: Any, action: str) -> dict[str, Any]:  # noqa: ARG002
            calls.append(("approve", ids))
            return {"total": len(ids), "success_count": len(ids), "failed_count": 0, "failed_ids": []}

        async def batch_reject(self, ids: Any, add_to_whitelist: bool) -> dict[str, Any]:  # noqa: ARG002
            calls.append(("reject", ids))
            return {"total": len(ids), "success_count": len(ids), "failed_count": 0, "failed_ids": []}

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    approve_response = await batch_approve_pending(_Request({"item_ids": item_ids}), user="admin")
    reject_response = await batch_reject_pending(_Request({"item_ids": item_ids}), user="admin")

    assert isinstance(approve_response, JSONResponse)
    assert approve_response.status_code == 400
    assert isinstance(reject_response, JSONResponse)
    assert reject_response.status_code == 400
    assert calls == []


@pytest.mark.asyncio
async def test_pending_approve_rejects_unknown_action_with_400(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, Any, str]] = []

    class Queue:
        async def approve(self, item_id: str, action: str) -> Any:
            calls.append(("approve", item_id, action))
            return SimpleNamespace(
                item_id=item_id,
                status="approved",
                resolved_action=action,
                resolved_at="2026-06-09T00:00:00+00:00",
            )

        async def batch_approve(self, item_ids: list[str], action: str) -> dict[str, Any]:
            calls.append(("batch_approve", item_ids, action))
            return {"total": len(item_ids), "success_count": len(item_ids), "failed_count": 0, "failed_ids": []}

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    single_response = await approve_pending_item(_Request({"action": "drop_db"}), item_id="item-1", user="admin")
    batch_response = await batch_approve_pending(
        _Request({"item_ids": ["item-1"], "action": "drop_db"}),
        user="admin",
    )

    assert isinstance(single_response, JSONResponse)
    assert single_response.status_code == 400
    assert isinstance(batch_response, JSONResponse)
    assert batch_response.status_code == 400
    single_body = json.loads(single_response.body)
    batch_body = json.loads(batch_response.body)
    assert single_body["error"]["code"] == "dedup.pending.invalid_action"
    assert batch_body["error"]["code"] == "dedup.pending.invalid_action"
    assert calls == []


@pytest.mark.asyncio
async def test_pending_single_actions_reject_blank_item_id_before_queue_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str]] = []

    class Queue:
        async def approve(self, item_id: str, action: str) -> Any:  # noqa: ARG002
            calls.append(("approve", item_id))
            return None

        async def reject(self, item_id: str, add_to_whitelist: bool) -> Any:  # noqa: ARG002
            calls.append(("reject", item_id))
            return None

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    approve_response = await approve_pending_item(_Request({}), item_id=" ", user="admin")
    reject_response = await reject_pending_item(_Request({}), item_id=" ", user="admin")

    assert isinstance(approve_response, JSONResponse)
    assert approve_response.status_code == 400
    assert isinstance(reject_response, JSONResponse)
    assert reject_response.status_code == 400
    approve_body = json.loads(approve_response.body)
    reject_body = json.loads(reject_response.body)
    assert approve_body["error"]["code"] == "dedup.pending.invalid_item_id"
    assert reject_body["error"]["code"] == "dedup.pending.invalid_item_id"
    assert calls == []


@pytest.mark.parametrize(
    "path",
    [
        "/admin/api/dedup/pending/batch/approve",
        "/admin/api/dedup/pending/batch/reject",
        "/admin/api/dedup/pending/item-1/approve",
        "/admin/api/dedup/pending/item-1/reject",
    ],
)
def test_pending_action_endpoints_return_400_for_json_array_body(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    class Queue:
        async def batch_approve(self, item_ids: list[str], action: str) -> Any:  # noqa: ARG002
            raise AssertionError("non-object JSON must not reach pending queue")

        async def batch_reject(self, item_ids: list[str], add_to_whitelist: bool) -> Any:  # noqa: ARG002
            raise AssertionError("non-object JSON must not reach pending queue")

        async def approve(self, item_id: str, action: str) -> Any:  # noqa: ARG002
            raise AssertionError("non-object JSON must not reach pending queue")

        async def reject(self, item_id: str, add_to_whitelist: bool) -> Any:  # noqa: ARG002
            raise AssertionError("non-object JSON must not reach pending queue")

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    with _make_client() as client:
        response = client.post(path, json=[])

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["message"] == "JSON_OBJECT_REQUIRED"


@pytest.mark.parametrize(
    ("path", "method_name"),
    [
        ("/admin/api/dedup/pending/item-1/approve", "approve"),
        ("/admin/api/dedup/pending/batch/approve", "batch_approve"),
    ],
)
def test_pending_approve_persist_failure_returns_stable_error(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    method_name: str,
) -> None:
    class Queue:
        async def approve(self, item_id: str, action: str) -> Any:  # noqa: ARG002
            raise OSError("database is locked")

        async def batch_approve(self, item_ids: list[str], action: str) -> Any:  # noqa: ARG002
            raise OSError("database is locked")

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    payload = {"item_ids": ["item-1"]} if method_name == "batch_approve" else {}
    with _make_client() as client:
        response = client.post(path, json=payload)

    assert response.status_code == 503
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "dedup.pending.persist_failed"
    assert "待确认队列未保存" in body["error"]["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("add_to_whitelist", ["maybe", 2, []])
async def test_pending_reject_rejects_invalid_add_to_whitelist_flag(
    monkeypatch: pytest.MonkeyPatch,
    add_to_whitelist: Any,
) -> None:
    calls: list[tuple[str, Any, Any]] = []

    class Queue:
        async def reject(self, item_id: str, parsed_add_to_whitelist: bool) -> Any:
            calls.append(("reject", item_id, parsed_add_to_whitelist))
            return SimpleNamespace(
                item_id=item_id,
                status="rejected",
                resolved_action="reject",
                resolved_at="2026-06-09T00:00:00+00:00",
            )

        async def batch_reject(self, item_ids: list[str], parsed_add_to_whitelist: bool) -> dict[str, Any]:
            calls.append(("batch_reject", item_ids, parsed_add_to_whitelist))
            return {"total": len(item_ids), "success_count": len(item_ids), "failed_count": 0, "failed_ids": []}

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    single_response = await reject_pending_item(
        _Request({"add_to_whitelist": add_to_whitelist}),
        item_id="item-1",
        user="admin",
    )
    batch_response = await batch_reject_pending(
        _Request({"item_ids": ["item-2"], "add_to_whitelist": add_to_whitelist}),
        user="admin",
    )

    assert isinstance(single_response, JSONResponse)
    assert single_response.status_code == 400
    assert isinstance(batch_response, JSONResponse)
    assert batch_response.status_code == 400
    single_body = json.loads(single_response.body)
    batch_body = json.loads(batch_response.body)
    assert single_body["error"]["code"] == "dedup.pending.invalid_add_to_whitelist"
    assert batch_body["error"]["code"] == "dedup.pending.invalid_add_to_whitelist"
    assert calls == []


@pytest.mark.parametrize(
    ("path", "method_name"),
    [
        ("/admin/api/dedup/pending/item-1/reject", "reject"),
        ("/admin/api/dedup/pending/batch/reject", "batch_reject"),
    ],
)
def test_pending_reject_persist_failure_returns_stable_error(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    method_name: str,
) -> None:
    class Queue:
        async def reject(self, item_id: str, add_to_whitelist: bool) -> Any:  # noqa: ARG002
            raise OSError("database is locked")

        async def batch_reject(self, item_ids: list[str], add_to_whitelist: bool) -> Any:  # noqa: ARG002
            raise OSError("database is locked")

    monkeypatch.setattr(dedup_module, "get_pending_queue", lambda: Queue())

    payload = {"item_ids": ["item-1"]} if method_name == "batch_reject" else {}
    with _make_client() as client:
        response = client.post(path, json=payload)

    assert response.status_code == 503
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "dedup.pending.persist_failed"
    assert "待确认队列未保存" in body["error"]["message"]
