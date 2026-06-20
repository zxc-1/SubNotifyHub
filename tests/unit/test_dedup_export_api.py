from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user


@pytest.fixture()
def client(monkeypatch):
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    with TestClient(app) as c:
        yield c


def _unwrap_success(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("success") is True and isinstance(payload.get("data"), dict):
        return payload["data"]
    return payload


def test_dedup_export_json_uses_groups_and_cleaner_signature(client: TestClient, monkeypatch):
    calls: dict[str, Any] = {}
    groups = [{"group_id": "g1"}]

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            calls["task_id"] = task_id
            return groups

    class _Cleaner:
        def export_duplicates(self, got_groups, include_recommended=False):
            calls["groups"] = got_groups
            calls["include_recommended"] = include_recommended
            return json.dumps(
                {
                    "export_time": "2025-01-01T00:00:00+00:00",
                    "total_groups": 1,
                    "total_files": 0,
                    "total_reclaimable_size": 0,
                    "groups": [
                        {
                            "group_id": "g1",
                            "media_title": "stub",
                            "media_id": None,
                            "media_type": "normal",
                            "match_type": "exact",
                            "is_exact_duplicate": True,
                            "file_count": 0,
                            "total_size": 0,
                            "reclaimable_size": 0,
                            "recommended_file_id": None,
                            "files": [],
                        }
                    ],
                }
            )

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    resp = client.get("/admin/api/dedup/export?format=json&task_id=task-123&include_recommended=true")
    assert resp.status_code == 200

    body = _unwrap_success(resp.json())
    assert body["total_groups"] == 1
    assert body["groups"][0]["group_id"] == "g1"
    assert calls["task_id"] == "task-123"
    assert calls["groups"] == groups
    assert calls["include_recommended"] is True


def test_dedup_export_json_no_scan_result_returns_404(client: TestClient, monkeypatch):
    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            return None

    class _Cleaner:
        def export_duplicates(self, got_groups, include_recommended=False):
            raise AssertionError("export_duplicates should not be called when scan result is None")

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    resp = client.get("/admin/api/dedup/export?format=json")
    assert resp.status_code == 404
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.no_scan_result"


def test_dedup_export_rejects_blank_task_id(client: TestClient, monkeypatch):
    calls: list[str | None] = []

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            calls.append(task_id)
            return []

    class _Cleaner:
        def export_duplicates(self, got_groups, include_recommended=False):  # noqa: ARG002
            return json.dumps(
                {
                    "export_time": "2025-01-01T00:00:00+00:00",
                    "total_groups": 0,
                    "total_files": 0,
                    "total_reclaimable_size": 0,
                    "groups": [],
                }
            )

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    resp = client.get("/admin/api/dedup/export?format=json&task_id=")

    assert resp.status_code == 400
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.invalid_task_id"
    assert calls == []


def test_dedup_export_json_strips_task_id_before_scanner_lookup(client: TestClient, monkeypatch):
    calls: dict[str, Any] = {}

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            calls["task_id"] = task_id
            return []

    class _Cleaner:
        def export_duplicates(self, got_groups, include_recommended=False):  # noqa: ARG002
            return json.dumps(
                {
                    "export_time": "2025-01-01T00:00:00+00:00",
                    "total_groups": 0,
                    "total_files": 0,
                    "total_reclaimable_size": 0,
                    "groups": [],
                }
            )

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    resp = client.get("/admin/api/dedup/export?format=json&task_id=%20task-123%20")

    assert resp.status_code == 200
    assert calls["task_id"] == "task-123"


def test_dedup_export_json_returns_stable_load_failed_when_scan_result_read_raises(client: TestClient, monkeypatch):
    class _Scanner:
        async def get_duplicate_groups(self, task_id):  # noqa: ARG002
            raise RuntimeError("scan store unavailable")

    class _Cleaner:
        def export_duplicates(self, got_groups, include_recommended=False):  # noqa: ARG002
            raise AssertionError("export_duplicates should not be called when scan result load fails")

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    resp = client.get("/admin/api/dedup/export?format=json&task_id=task-123")

    assert resp.status_code == 500
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.load_failed"


def test_dedup_export_csv_rejects_blank_task_id(client: TestClient, monkeypatch):
    calls: list[str | None] = []

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            calls.append(task_id)
            return []

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    resp = client.get("/admin/api/dedup/export/csv?task_id=")

    assert resp.status_code == 400
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.clean.invalid_task_id"
    assert calls == []


def test_dedup_export_csv_returns_stable_load_failed_when_scan_result_read_raises(client: TestClient, monkeypatch):
    class _Scanner:
        async def get_duplicate_groups(self, task_id):  # noqa: ARG002
            raise RuntimeError("scan store unavailable")

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    resp = client.get("/admin/api/dedup/export/csv?task_id=task-123")

    assert resp.status_code == 500
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.export.load_failed"


def test_dedup_export_csv_returns_stable_error_when_csv_serialization_raises(client: TestClient, monkeypatch):
    class _Scanner:
        async def get_duplicate_groups(self, task_id):  # noqa: ARG002
            return []

    def fail_export_to_csv(*args, **kwargs):  # noqa: ARG001
        raise RuntimeError("csv serialization exploded")

    import services.dedup.utils as dedup_utils

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_utils, "export_to_csv", fail_export_to_csv)

    resp = client.get("/admin/api/dedup/export/csv?task_id=task-123")

    assert resp.status_code == 500
    payload = resp.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.export.export_failed"


def test_dedup_export_csv_strips_task_id_before_scanner_lookup(client: TestClient, monkeypatch):
    calls: list[str | None] = []

    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            calls.append(task_id)
            return []

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())

    resp = client.get("/admin/api/dedup/export/csv?task_id=%20task-123%20")

    assert resp.status_code == 200
    assert calls == ["task-123"]
