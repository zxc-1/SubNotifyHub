from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin import routes_hotlist
from admin.routes_auth import _read_mapping_or_form
from admin.routes_base import get_admin_user
from admin.routes_hotlist import _read_json_object
from core.bootstrap import create_app
from services.dedup.api.base import _json_object_or_error
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models import CleanResult


@dataclass
class JsonRequestStub:
    payload: Any = None
    json_exc: Exception | None = None
    form_payload: dict[str, Any] | None = None

    async def json(self) -> Any:
        if self.json_exc is not None:
            raise self.json_exc
        return self.payload

    async def form(self) -> dict[str, Any]:
        return dict(self.form_payload or {})


@pytest.mark.asyncio
async def test_dedup_json_object_helper_accepts_only_json_objects() -> None:
    assert await _json_object_or_error(JsonRequestStub({"file_ids": []})) == {"file_ids": []}

    for payload in ([], "text", 1):
        with pytest.raises(HTTPException) as exc:
            await _json_object_or_error(JsonRequestStub(payload))
        assert exc.value.status_code == 400
        assert exc.value.detail == "JSON_OBJECT_REQUIRED"

    with pytest.raises(HTTPException) as exc:
        await _json_object_or_error(JsonRequestStub(json_exc=ValueError("bad json")))
    assert exc.value.status_code == 400
    assert exc.value.detail == "INVALID_JSON"


@pytest.mark.asyncio
async def test_admin_auth_json_reader_rejects_non_object_json_and_falls_back_to_form() -> None:
    assert await _read_mapping_or_form(JsonRequestStub({"username": "admin"})) == {"username": "admin"}
    assert await _read_mapping_or_form(JsonRequestStub(json_exc=ValueError("bad json"), form_payload={"username": "form"})) == {"username": "form"}

    with pytest.raises(HTTPException) as exc:
        await _read_mapping_or_form(JsonRequestStub([]))
    assert exc.value.status_code == 400
    assert exc.value.detail == "JSON_OBJECT_REQUIRED"


@pytest.mark.asyncio
async def test_admin_hotlist_json_reader_rejects_non_object_json() -> None:
    assert await _read_json_object(JsonRequestStub({"chat_id": 1})) == {"chat_id": 1}

    with pytest.raises(HTTPException) as exc:
        await _read_json_object(JsonRequestStub([]))
    assert exc.value.status_code == 400
    assert exc.value.detail == "JSON_OBJECT_REQUIRED"

    with pytest.raises(HTTPException) as exc:
        await _read_json_object(JsonRequestStub(json_exc=ValueError("bad json")))
    assert exc.value.status_code == 400
    assert exc.value.detail == "INVALID_JSON"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler", "payload"),
    [
        (routes_hotlist.admin_hotlist_add, {"chat_id": "oops", "url": "https://example.test/list"}),
        (routes_hotlist.admin_hotlist_delete, {"chat_id": "oops", "list_key": "demo"}),
        (routes_hotlist.admin_hotlist_patch, {"chat_id": "oops", "list_key": "demo", "patch": {}}),
        (routes_hotlist.admin_hotlist_backfill_next, {"chat_id": "oops", "list_key": "demo"}),
    ],
)
async def test_admin_hotlist_mutation_endpoints_reject_corrupt_chat_id(handler, payload) -> None:  # noqa: ANN001
    with pytest.raises(HTTPException) as exc:
        await handler(JsonRequestStub(payload), user="admin")

    assert exc.value.status_code == 400
    assert str(exc.value.detail).startswith("BAD_REQUEST")


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user():
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


def test_dedup_clean_endpoint_returns_400_for_json_array_body(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Cleaner:
        async def clean_files(self, request):
            raise AssertionError("non-object JSON must not reach cleaner")

        async def preview_clean(self, request):
            raise AssertionError("non-object JSON must not reach cleaner")

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/clean", json=[])

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["message"] == "JSON_OBJECT_REQUIRED"


def test_dedup_clean_endpoint_still_accepts_json_object_body(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Cleaner:
        async def clean_files(self, request):
            assert request.file_ids == ["file-1"]
            return CleanResult(success_count=1, failed_count=0, skipped_count=0)

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/clean", json={"file_ids": ["file-1"], "action": "trash"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["success_count"] == 1


def test_dedup_whitelist_directory_rejects_non_string_path(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Whitelist:
        async def add_directory(self, path: str, reason: str = ""):
            raise AssertionError("non-string path must not reach whitelist manager")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: _Whitelist())

    app = create_app()

    def _admin_user():
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/admin/api/dedup/whitelist/directory", json={"path": ["/media/protected"]})

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["message"] == "path 必须是非空字符串"


def test_dedup_whitelist_file_rejects_non_string_path(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Whitelist:
        async def add_file(self, file_id: str, path: str, reason: str = ""):
            raise AssertionError("non-string path must not reach whitelist manager")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: _Whitelist())

    app = create_app()

    def _admin_user():
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/admin/api/dedup/whitelist/file", json={"file_id": "file-1", "path": ["/media/protected.mkv"]})

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["message"] == "path 必须是非空字符串"


def test_dedup_schedule_endpoints_reject_non_object_json_body(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Scheduler:
        async def get_config(self):
            return type(
                "_Cfg",
                (),
                {
                    "enabled": False,
                    "cron_expression": "0 3 * * *",
                    "auto_clean": False,
                    "use_incremental": True,
                    "interval_hours": 24,
                    "scan_target": "all",
                    "clean_mode": "trash",
                    "notify_on_complete": True,
                },
            )()

        async def update_config(self, _config):
            raise AssertionError("non-object JSON must not reach scheduler.update_config")

        async def trigger_now(self):
            raise AssertionError("non-object JSON must not reach scheduler.trigger_now")

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: _Scheduler())

    with _make_client() as client:
        response_config = client.put("/admin/api/dedup/schedule/config", json=[])
        response_trigger = client.post("/admin/api/dedup/schedule/trigger", json=[])

    for response in (response_config, response_trigger):
        assert response.status_code == 400
        payload = response.json()
        assert payload["error"]["message"] == "JSON_OBJECT_REQUIRED"


def test_dedup_config_endpoint_rejects_non_object_scoring_config(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Store:
        async def save_config(self, _config):
            raise AssertionError("invalid scoring_config must not reach save_config")

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: _Store())

    with _make_client() as client:
        response = client.put(
            "/admin/api/dedup/config",
            json={"scoring_config": []},
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["message"] == "JSON_OBJECT_REQUIRED"


def test_dedup_config_endpoint_rejects_non_array_adult_dirs(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Store:
        async def save_config(self, _config):
            raise AssertionError("invalid adult_dirs must not reach save_config")

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: _Store())

    with _make_client() as client:
        response = client.put(
            "/admin/api/dedup/config",
            json={"adult_dirs": "/AV"},
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["message"] == "adult_dirs 必须是字符串数组"


def test_dedup_config_endpoint_rejects_non_numeric_scoring_weight(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Store:
        async def save_config(self, _config):
            raise AssertionError("invalid scoring weight must not reach save_config")

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: _Store())

    with _make_client() as client:
        response = client.put(
            "/admin/api/dedup/config",
            json={
                "scoring_config": {
                    "normal_weights": {"resolution": "30"},
                },
            },
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["message"] == "scoring_config.normal_weights.resolution 必须是数字"


def test_dedup_schedule_config_parses_false_string_booleans(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _Scheduler:
        async def get_config(self):
            return type(
                "_Cfg",
                (),
                {
                    "enabled": True,
                    "cron_expression": "0 3 * * *",
                    "auto_clean": True,
                    "use_incremental": True,
                    "interval_hours": 24,
                    "scan_target": "all",
                    "clean_mode": "trash",
                    "notify_on_complete": True,
                },
            )()

        async def update_config(self, config):
            seen["config"] = config
            return True

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: _Scheduler())

    with _make_client() as client:
        response = client.put(
            "/admin/api/dedup/schedule/config",
            json={"enabled": "false", "clean_enabled": "false", "use_incremental": "false"},
        )

    assert response.status_code == 200
    config = seen["config"]
    assert config.enabled is False
    assert config.auto_clean is False
    assert config.use_incremental is False


def test_dedup_notify_config_parses_false_string_booleans(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _Notifier:
        async def update_config(self, config):
            seen["config"] = config

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: _Notifier())

    with _make_client() as client:
        response = client.put(
            "/admin/api/dedup/notify/config",
            json={
                "enabled": "false",
                "on_scan_complete": "false",
                "on_clean_complete": "false",
                "on_duplicate_found": "false",
                "on_error": "false",
            },
        )

    assert response.status_code == 200
    config = seen["config"]
    assert config.enabled is False
    assert config.on_scan_complete is False
    assert config.on_clean_complete is False
    assert config.on_duplicate_detected is False
    assert config.on_error is False


def test_dedup_monitor_config_parses_false_string_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _Monitor:
        async def update_config(self, config):
            seen["config"] = config

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.put(
            "/admin/api/dedup/monitor/config",
            json={"enabled": "false", "strategy": "notify", "score_threshold": 0.75},
        )

    assert response.status_code == 200
    config = seen["config"]
    assert config.enabled is False
    assert config.strategy == "notify"
    assert config.score_threshold == 0.75
