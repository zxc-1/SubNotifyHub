from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import admin.routes_dedup_api as dedup_alias_module
import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user


@pytest.fixture()
def client():
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    with TestClient(app) as c:
        yield c


def _install_export_stubs(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Scanner:
        async def get_duplicate_groups(self, task_id):
            return [{"group_id": task_id or "g1"}]

    class _Cleaner:
        def export_duplicates(self, got_groups, include_recommended=False):
            # Full-shape blob matching ExportDuplicatesResponse schema;
            # `include_recommended` is threaded into the payload only for
            # test traceability by encoding it into media_id of each group.
            return json.dumps(
                {
                    "export_time": "2025-01-01T00:00:00+00:00",
                    "total_groups": len(got_groups),
                    "total_files": 0,
                    "total_reclaimable_size": 0,
                    "groups": [
                        {
                            "group_id": g.get("group_id", "g1"),
                            "media_title": "stub",
                            "media_id": f"include_recommended={include_recommended}",
                            "media_type": "normal",
                            "match_type": "exact",
                            "is_exact_duplicate": True,
                            "file_count": 0,
                            "total_size": 0,
                            "reclaimable_size": 0,
                            "recommended_file_id": None,
                            "files": [],
                        }
                        for g in got_groups
                    ],
                }
            )

    monkeypatch.setattr(dedup_module, "get_media_scanner", lambda: _Scanner())
    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())


def test_legacy_api_dedup_alias_emits_observation_event(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_export_stubs(monkeypatch)
    events: list[dict[str, Any]] = []

    def _fake_detail(msg, *args, **kwargs):
        events.append({"msg": msg, "args": args, "kwargs": kwargs})

    monkeypatch.setattr(dedup_alias_module.logger, "detail", _fake_detail)

    resp = client.get("/api/dedup/export?format=json&task_id=legacy-task")

    assert resp.status_code == 200
    assert any(
        item["kwargs"].get("事件") == "admin_dedup_legacy_alias_hit"
        and item["kwargs"].get("path") == "/api/dedup/export"
        and item["kwargs"].get("method") == "GET"
        for item in events
    )


def test_admin_api_dedup_namespace_does_not_emit_legacy_alias_observation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_export_stubs(monkeypatch)
    events: list[dict[str, Any]] = []

    def _fake_detail(msg, *args, **kwargs):
        events.append({"msg": msg, "args": args, "kwargs": kwargs})

    monkeypatch.setattr(dedup_alias_module.logger, "detail", _fake_detail)

    resp = client.get("/admin/api/dedup/export?format=json&task_id=canonical-task")

    assert resp.status_code == 200
    assert events == []
