from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.api.schedule import get_schedule_config, get_schedule_status, update_schedule_config
from services.dedup.services.scheduler import DedupScheduler, ScheduleConfig


class _Request:
    def __init__(self, body: dict[str, Any]) -> None:
        self._body = body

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
async def test_get_schedule_config_returns_stable_load_failed_when_store_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Store:
        async def get_json(self, key: str) -> dict[str, Any] | None:  # noqa: ARG002
            raise OSError("schedule state unreadable")

    scheduler = DedupScheduler(config_store=Store())
    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: scheduler)

    response = await get_schedule_config(_Request({}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.schedule.config_load_failed"


@pytest.mark.asyncio
async def test_get_schedule_status_returns_stable_load_failed_when_store_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Store:
        async def get_json(self, key: str) -> dict[str, Any] | None:  # noqa: ARG002
            raise OSError("schedule state unreadable")

    scheduler = DedupScheduler(config_store=Store())
    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: scheduler)

    response = await get_schedule_status(_Request({}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.schedule.status_load_failed"


@pytest.mark.asyncio
async def test_update_schedule_config_parses_string_false_bool_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, ScheduleConfig] = {}

    class Scheduler:
        async def get_config(self) -> ScheduleConfig:
            return ScheduleConfig(enabled=True, auto_clean=True, use_incremental=True)

        async def update_config(self, config: ScheduleConfig) -> bool:
            captured["config"] = config
            return True

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: Scheduler())

    response = await update_schedule_config(
        _Request(
            {
                "enabled": "false",
                "clean_enabled": "false",
                "use_incremental": "false",
            }
        ),
        user="admin",
    )

    config = captured["config"]
    assert response["success"] is True
    assert config.enabled is False
    assert config.auto_clean is False
    assert config.use_incremental is False
    assert response["data"]["enabled"] is False
    assert response["data"]["clean_enabled"] is False
    assert response["data"]["use_incremental"] is False


@pytest.mark.asyncio
async def test_update_schedule_config_returns_stable_load_failed_when_old_config_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Store:
        async def get_json(self, key: str) -> dict[str, Any] | None:  # noqa: ARG002
            raise OSError("schedule state unreadable")

    scheduler = DedupScheduler(config_store=Store())
    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: scheduler)

    response = await update_schedule_config(_Request({"enabled": True}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.schedule.config_load_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["enabled", "clean_enabled", "use_incremental"])
async def test_update_schedule_config_rejects_unknown_bool_literals(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
) -> None:
    captured: list[ScheduleConfig] = []

    class Scheduler:
        async def get_config(self) -> ScheduleConfig:
            return ScheduleConfig(enabled=True, auto_clean=True, use_incremental=True)

        async def update_config(self, config: ScheduleConfig) -> bool:
            captured.append(config)
            return True

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: Scheduler())

    response = await update_schedule_config(_Request({field: "maybe"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.schedule.invalid_bool_field"
    assert captured == []


@pytest.mark.asyncio
async def test_update_schedule_config_preserves_enabled_when_field_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, ScheduleConfig] = {}

    class Scheduler:
        async def get_config(self) -> ScheduleConfig:
            return ScheduleConfig(enabled=True, cron_expression="0 3 * * *", auto_clean=False, use_incremental=True)

        async def update_config(self, config: ScheduleConfig) -> bool:
            captured["config"] = config
            return True

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: Scheduler())

    response = await update_schedule_config(_Request({"scan_cron": "*/5 * * * *"}), user="admin")

    config = captured["config"]
    assert response["success"] is True
    assert config.enabled is True
    assert config.cron_expression == "*/5 * * * *"
    assert response["data"]["enabled"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("scan_cron", [123, False, []])
async def test_update_schedule_config_rejects_non_string_scan_cron(
    monkeypatch: pytest.MonkeyPatch,
    scan_cron: Any,
) -> None:
    captured: list[ScheduleConfig] = []

    class Scheduler:
        async def get_config(self) -> ScheduleConfig:
            return ScheduleConfig(enabled=True, cron_expression="0 3 * * *", auto_clean=False, use_incremental=True)

        async def update_config(self, config: ScheduleConfig) -> bool:
            captured.append(config)
            return True

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: Scheduler())

    response = await update_schedule_config(_Request({"scan_cron": scan_cron}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.schedule.invalid_scan_cron"
    assert captured == []


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("put", "/admin/api/dedup/schedule/config"),
        ("post", "/admin/api/dedup/schedule/trigger"),
    ],
)
def test_schedule_write_endpoints_return_400_for_json_array_body(
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
) -> None:
    class Scheduler:
        async def get_config(self) -> ScheduleConfig:
            raise AssertionError("non-object JSON must not reach scheduler")

        async def update_config(self, config: ScheduleConfig) -> bool:  # noqa: ARG002
            raise AssertionError("non-object JSON must not reach scheduler")

        async def trigger_now(self) -> str:
            raise AssertionError("non-object JSON must not reach scheduler")

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: Scheduler())

    with _make_client() as client:
        response = getattr(client, method)(path, json=[])

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["message"] == "JSON_OBJECT_REQUIRED"


def test_trigger_scheduled_task_rejects_unsupported_task_type(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class Scheduler:
        async def trigger_now(self) -> str:
            calls.append("trigger")
            return "manual-123"

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: Scheduler())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/schedule/trigger", json={"task_type": "clean"})

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.schedule.invalid_task_type"
    assert calls == []


def test_trigger_scheduled_task_accepts_empty_body_and_defaults_to_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class Scheduler:
        async def trigger_now(self) -> str:
            calls.append("trigger")
            return "manual-123"

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: Scheduler())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/schedule/trigger")

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["task_type"] == "scan"
    assert payload["data"]["task_id"] == "manual-123"
    assert calls == ["trigger"]


def test_trigger_scheduled_task_rejects_malformed_json_without_triggering(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class Scheduler:
        async def trigger_now(self) -> str:
            calls.append("trigger")
            return "manual-123"

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: Scheduler())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/schedule/trigger",
            content="{",
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["message"] == "INVALID_JSON"
    assert calls == []


def test_trigger_scheduled_task_rejects_whitespace_json_body_without_triggering(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class Scheduler:
        async def trigger_now(self) -> str:
            calls.append("trigger")
            return "manual-123"

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: Scheduler())

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/schedule/trigger",
            content="   ",
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["message"] == "INVALID_JSON"
    assert calls == []


def test_trigger_scheduled_task_returns_stable_error_when_scheduler_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class Scheduler:
        async def trigger_now(self) -> str:
            raise OSError("schedule state is read-only")

    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: Scheduler())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/schedule/trigger", json={"task_type": "scan"})

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.schedule.trigger_failed"
