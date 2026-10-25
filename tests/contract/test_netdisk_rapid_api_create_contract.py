from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.netdisk_rapid.api_schemas import RapidTaskCreateRequest
from services.netdisk_rapid.models import RapidBatchSubmitReceipt, RapidSubmitReceipt


def test_create_request_keeps_legacy_shape_readable_for_explicit_retirement() -> None:
    payload = RapidTaskCreateRequest(source_type="openlist_path", path="/movie.mkv", target_type="115_normal", target_cid="0")
    assert payload.target_type == "115_normal"
    assert payload.target_cid == "0"
    assert payload.targets is None


@pytest.mark.parametrize("source_type", ["provider_share_entry", "provider_share_directory"])
def test_create_request_accepts_native_share_reference_and_strips_fields(source_type: str) -> None:
    payload = RapidTaskCreateRequest(
        source_type=source_type, raw_url=" https://123pan.com/s/test ", entry_ref=" dir-or-file ", password=" code ", target_type="115_normal", target_cid=" 0 "
    )
    assert payload.raw_url == "https://123pan.com/s/test"
    assert payload.entry_ref == "dir-or-file"
    assert payload.password == "code"
    assert payload.target_cid == "0"
    assert payload.targets is None


@pytest.mark.parametrize("source_type", ["provider_share_entry", "provider_share_directory"])
@pytest.mark.parametrize("missing", ["raw_url", "entry_ref"])
def test_create_request_requires_native_share_url_and_reference(source_type: str, missing: str) -> None:
    body = {"source_type": source_type, "raw_url": "https://123pan.com/s/test", "entry_ref": "entry", "target_type": "115_normal", "target_cid": "0"}
    body.pop(missing)
    with pytest.raises(ValidationError, match=missing):
        RapidTaskCreateRequest(**body)


def test_create_request_keeps_multiple_targets_parseable_for_explicit_rejection() -> None:
    payload = RapidTaskCreateRequest(
        source_type="share_url",
        raw_url="https://123pan.com/s/test",
        target_type="115_normal",
        target_cid="0",
        targets=[{"target_type": "115_normal", "target_cid": "0", "label": "main"}, {"target_type": "115_normal", "target_cid": "123", "label": "backup"}],
    )
    assert len(payload.targets or []) == 2
    assert payload.targets[1].label == "backup"


class _Facade:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def submit_selection(self, **kwargs):
        self.calls.append(("selection", kwargs))
        return [RapidSubmitReceipt("task-native", "task", "pending", datetime.now(UTC))]

    async def submit_directory(self, **kwargs):
        self.calls.append(("directory", kwargs))
        return RapidBatchSubmitReceipt("batch-native", "batch", "pending", "pending", None, 0, datetime.now(UTC))

    async def submit_share(self, **kwargs):
        self.calls.append(("share", kwargs))
        return RapidSubmitReceipt("task-share", "task", "pending", datetime.now(UTC))

    async def submit_multi_target(self, **kwargs):
        self.calls.append(("multi", kwargs))
        raise AssertionError("multi-target execution is outside native Rapid scope")

    async def submit_openlist_path(self, **kwargs):
        self.calls.append(("legacy-path", kwargs))
        raise AssertionError("retired sources must not execute")

    submit_openlist_share = submit_openlist_path
    submit_openlist_directory = submit_openlist_path


def _client(facade: _Facade) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "admin"
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    app.state.netdisk_rapid = SimpleNamespace(facade=facade)
    return TestClient(app)


def _native_body(source_type: str = "provider_share_entry") -> dict:
    return {
        "source_type": source_type,
        "raw_url": "https://123pan.com/s/test",
        "entry_ref": "entry-ref",
        "password": "code",
        "target_type": "115_normal",
        "target_cid": "123",
    }


def test_native_entry_uses_same_selection_facade_as_share_browser() -> None:
    facade = _Facade()
    with _client(facade) as client:
        response = client.post("/api/netdisk-rapid/tasks", json=_native_body())
    assert response.status_code == 202
    assert response.json()["data"]["task_id"] == "task-native"
    assert response.json()["data"]["kind"] == "task"
    assert facade.calls == [
        ("selection", {"raw_url": "https://123pan.com/s/test", "password": "code", "refs": ["entry-ref"], "target_cid": "123", "target_type": "115_normal"})
    ]


def test_native_directory_uses_same_directory_facade_and_batch_options() -> None:
    facade = _Facade()
    with _client(facade) as client:
        response = client.post("/api/netdisk-rapid/tasks", json={**_native_body("provider_share_directory"), "recursive": True, "concurrency": 3})
    assert response.status_code == 202
    data = response.json()["data"]
    assert data["kind"] == "batch"
    assert data["batch_id"] == "batch-native"
    assert data["expansion_status"] == "pending"
    assert len(facade.calls) == 1
    kind, call = facade.calls[0]
    assert kind == "directory"
    assert {key: value for key, value in call.items() if key != "options"} == {
        "raw_url": "https://123pan.com/s/test",
        "password": "code",
        "entry_ref": "entry-ref",
        "target_cid": "123",
        "target_type": "115_normal",
    }
    assert call["options"].recursive is True
    assert call["options"].concurrency == 3


@pytest.mark.parametrize("source_type", ["share_url", "provider_share_entry", "provider_share_directory"])
def test_native_multi_target_is_explicitly_unsupported_without_execution(source_type: str) -> None:
    facade = _Facade()
    with _client(facade) as client:
        response = client.post(
            "/api/netdisk-rapid/tasks",
            json={
                **_native_body(source_type),
                "targets": [{"target_type": "115_normal", "target_cid": "0"}, {"target_type": "115_normal", "target_cid": "123"}],
            },
        )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "RAPID_MULTI_TARGET_SOURCE_UNSUPPORTED"
    assert facade.calls == []


def test_native_empty_targets_is_rejected_without_single_target_fallback() -> None:
    facade = _Facade()
    with _client(facade) as client:
        response = client.post("/api/netdisk-rapid/tasks", json={**_native_body("share_url"), "targets": []})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "RAPID_TARGETS_REQUIRED"
    assert facade.calls == []


@pytest.mark.parametrize(
    "legacy",
    [
        {"source_type": "openlist_path", "path": "/movie.mkv"},
        {"source_type": "openlist_directory", "path": "/movies"},
        {"source_type": "openlist_share", "share_id": "old-share", "entry_path": "/movie.mkv"},
    ],
)
@pytest.mark.parametrize("targets", [None, [], [{"target_type": "115_normal", "target_cid": "0"}]])
def test_retired_sources_are_rejected_before_all_submission_paths(legacy: dict, targets: list | None) -> None:
    facade = _Facade()
    with _client(facade) as client:
        response = client.post("/api/netdisk-rapid/tasks", json={**legacy, "target_type": "115_normal", "target_cid": "0", "targets": targets})
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "OPENLIST_RETIRED"
    assert facade.calls == []


@pytest.mark.parametrize("target", [{"target_type": "115_open"}, {"targets": [{"target_type": "115_open", "target_cid": "0"}]}])
def test_115_open_new_submissions_are_rejected_without_execution(target: dict) -> None:
    facade = _Facade()
    with _client(facade) as client:
        response = client.post("/api/netdisk-rapid/tasks", json={**_native_body("share_url"), **target})
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "TARGET_TYPE_RETIRED"
    assert facade.calls == []
