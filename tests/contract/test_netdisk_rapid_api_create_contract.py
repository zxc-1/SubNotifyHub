from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.netdisk_rapid.api_schemas import RapidTaskCreateRequest
from services.netdisk_rapid.models import RapidBatchSubmitReceipt


def test_create_request_accepts_legacy_single_target():
    payload = RapidTaskCreateRequest(
        source_type="openlist_path",
        path="/movie.mkv",
        target_type="115_normal",
        target_cid="0",
    )

    assert payload.target_type == "115_normal"
    assert payload.target_cid == "0"
    assert payload.targets is None


def test_create_request_accepts_multi_targets():
    payload = RapidTaskCreateRequest(
        source_type="openlist_path",
        path="/movie.mkv",
        target_type="115_normal",
        target_cid="0",
        targets=[
            {"target_type": "115_normal", "target_cid": "0", "label": "main"},
            {"target_type": "115_normal", "target_cid": "123", "label": "backup"},
        ],
    )

    assert len(payload.targets or []) == 2
    assert payload.targets[1].label == "backup"


class _MultiTargetFacade:
    def __init__(self) -> None:
        self.multi_target_calls: list[dict] = []

    async def submit_multi_target(self, **kwargs):
        self.multi_target_calls.append(kwargs)
        return RapidBatchSubmitReceipt("batch-mt", "batch", "pending", "pending", 2, 2, datetime.now(UTC))


def _multi_target_client(facade: _MultiTargetFacade) -> TestClient:
    app = FastAPI()
    app.include_router(router)

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    app.state.netdisk_rapid = SimpleNamespace(facade=facade)
    return TestClient(app)


def test_submit_with_targets_routes_to_multi_target_and_returns_batch_receipt():
    facade = _MultiTargetFacade()
    with _multi_target_client(facade) as client:
        resp = client.post(
            "/api/netdisk-rapid/tasks",
            json={
                "source_type": "openlist_path",
                "path": "/movie.mkv",
                "target_type": "115_normal",
                "target_cid": "0",
                "targets": [
                    {"target_type": "115_normal", "target_cid": "0", "label": "main"},
                    {"target_type": "115_normal", "target_cid": "123", "label": "backup"},
                ],
            },
        )

    assert resp.status_code == 202
    data = resp.json()["data"]
    assert data["kind"] == "batch"
    assert data["batch_id"] == "batch-mt"
    assert data["expansion_status"] == "pending"
    assert len(facade.multi_target_calls) == 1
    call = facade.multi_target_calls[0]
    assert call["source_type"] == "openlist_path"
    assert call["source_path"] == "/movie.mkv"
    assert [(item[0], item[1]) for item in call["targets"]] == [("115_normal", "0"), ("115_normal", "123")]


def test_submit_with_empty_targets_is_rejected_instead_of_legacy_fallback():
    facade = _MultiTargetFacade()
    with _multi_target_client(facade) as client:
        resp = client.post(
            "/api/netdisk-rapid/tasks",
            json={
                "source_type": "openlist_path",
                "path": "/movie.mkv",
                "target_type": "115_normal",
                "target_cid": "0",
                "targets": [],
            },
        )

    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "RAPID_TARGETS_REQUIRED"
    assert facade.multi_target_calls == []
