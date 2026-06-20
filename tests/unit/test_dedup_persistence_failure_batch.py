from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models import MonitorLog
from services.dedup.services.ingest_monitor import IngestMonitor
from services.dedup.services.scheduler import DedupScheduler


class FailingStore:
    def __init__(self) -> None:
        self.set_calls: list[tuple[str, dict[str, Any]]] = []

    async def get_json(self, key: str) -> dict[str, Any] | None:
        return None

    async def set_json(self, key: str, value: dict[str, Any]) -> None:
        self.set_calls.append((key, value))
        raise OSError("disk full")


class FailingMonitorLogStore:
    def __init__(self) -> None:
        self.log = MonitorLog(
            log_id="log-1",
            timestamp="2026-06-11T00:00:00+00:00",
            file_path="/library/new.mkv",
            file_name="new.mkv",
            media_id="tmdb-1",
            duplicate_of="/library/old.mkv",
            result="detected",
        )
        self.set_known_file_calls: list[Any] = []
        self.add_log_calls: list[MonitorLog] = []

    async def list_logs(self, limit: int = 1000) -> list[MonitorLog]:
        return [self.log]

    async def list_known_files(self) -> list[Any]:
        return []

    async def set_known_file(self, file: Any) -> None:
        self.set_known_file_calls.append(file)
        raise OSError("disk full")

    async def add_log(self, log: MonitorLog) -> None:
        self.add_log_calls.append(log)
        raise OSError("disk full")


class FailingMonitorLogReadStore:
    async def list_logs(self, limit: int = 1000) -> list[MonitorLog]:  # noqa: ARG002
        raise OSError("monitor log db unreadable")

    async def list_known_files(self) -> list[Any]:
        return []


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


def test_monitor_config_persistence_failure_returns_500(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FailingStore()
    monitor = IngestMonitor(config_store=store)
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: monitor)

    with _make_client() as client:
        response = client.put(
            "/admin/api/dedup/monitor/config",
            json={"enabled": True, "strategy": "merge", "score_threshold": 0.91},
        )

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.persist_failed"
    assert "配置未保存" in payload["error"]["message"]
    assert store.set_calls == [
        (
            "monitor_config",
            {"enabled": True, "strategy": "merge", "score_threshold": 0.91},
        )
    ]

    loaded = _run(monitor.get_config())
    assert loaded.enabled is False
    assert loaded.strategy == "notify"


def test_get_monitor_logs_returns_stable_logs_load_failed_when_store_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monitor = IngestMonitor(log_store=FailingMonitorLogReadStore())
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: monitor)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/monitor/logs")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.logs_load_failed"


def test_get_pending_monitor_logs_returns_stable_logs_load_failed_when_store_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monitor = IngestMonitor(log_store=FailingMonitorLogReadStore())
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: monitor)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/monitor/logs/pending")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.logs_load_failed"


def test_get_monitor_log_detail_returns_stable_logs_load_failed_when_store_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monitor = IngestMonitor(log_store=FailingMonitorLogReadStore())
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: monitor)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/monitor/logs/log-1")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.logs_load_failed"


@pytest.mark.parametrize(
    "endpoint",
    [
        "/admin/api/dedup/monitor/logs/log-1/merge",
        "/admin/api/dedup/monitor/logs/log-1/keep_new",
        "/admin/api/dedup/monitor/logs/log-1/keep_old",
        "/admin/api/dedup/monitor/logs/log-1/ignore",
    ],
)
def test_monitor_log_actions_return_logs_load_failed_when_store_read_raises(
    monkeypatch: pytest.MonkeyPatch,
    endpoint: str,
) -> None:
    monitor = IngestMonitor(log_store=FailingMonitorLogReadStore())
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: monitor)

    with _make_client() as client:
        response = client.post(endpoint)

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.logs_load_failed"


def test_monitor_batch_returns_logs_load_failed_when_store_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monitor = IngestMonitor(log_store=FailingMonitorLogReadStore())
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: monitor)

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/monitor/logs/batch",
            json={"log_ids": ["log-1"], "action": "merge"},
        )

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.logs_load_failed"


def test_schedule_config_persistence_failure_returns_500(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FailingStore()
    scheduler = DedupScheduler(config_store=store)
    monkeypatch.setattr(dedup_module, "get_scheduler", lambda: scheduler)

    with _make_client() as client:
        response = client.put(
            "/admin/api/dedup/schedule/config",
            json={
                "enabled": True,
                "scan_cron": "*/5 * * * *",
                "clean_enabled": True,
                "use_incremental": False,
            },
        )

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.schedule.persist_failed"
    assert "配置未保存" in payload["error"]["message"]
    assert store.set_calls == [
        (
            "schedule_state",
            {
                "version": 1,
                "config": {
                    "enabled": True,
                    "schedule_type": "cron",
                    "cron_expression": "*/5 * * * *",
                    "interval_hours": 24,
                    "scan_target": "all",
                    "use_incremental": False,
                    "auto_clean": True,
                    "clean_mode": "trash",
                    "notify_on_complete": True,
                },
                "status": {
                    "enabled": True,
                    "running": False,
                    "last_run_time": None,
                    "last_run_task_id": None,
                    "last_run_result": None,
                    "next_run_time": store.set_calls[0][1]["status"]["next_run_time"],
                    "total_runs": 0,
                    "successful_runs": 0,
                    "failed_runs": 0,
                },
                "updated_at": store.set_calls[0][1]["updated_at"],
            },
        )
    ]

    loaded = _run(scheduler.get_config())
    assert loaded.enabled is False
    assert loaded.use_incremental is True


def test_monitor_keep_new_persist_failure_is_not_reported_as_success(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FailingMonitorLogStore()
    monitor = IngestMonitor(log_store=store)
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: monitor)

    with _make_client() as client:
        response = client.post("/admin/api/dedup/monitor/logs/log-1/keep_new")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.persist_failed"
    assert "未保存" in payload["error"]["message"]

    loaded = _run(monitor.get_log_by_id("log-1"))
    assert loaded is not None
    assert loaded.result == "detected"
    assert loaded.action_taken is None
    assert "tmdb-1" not in monitor._known_files


@pytest.mark.parametrize(
    "endpoint",
    [
        "/admin/api/dedup/monitor/logs/log-1/merge",
        "/admin/api/dedup/monitor/logs/log-1/keep_old",
        "/admin/api/dedup/monitor/logs/log-1/ignore",
    ],
)
def test_monitor_log_action_persist_failure_is_not_reported_as_success(
    monkeypatch: pytest.MonkeyPatch,
    endpoint: str,
) -> None:
    store = FailingMonitorLogStore()
    monitor = IngestMonitor(log_store=store)
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: monitor)

    with _make_client() as client:
        response = client.post(endpoint)

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.persist_failed"

    loaded = _run(monitor.get_log_by_id("log-1"))
    assert loaded is not None
    assert loaded.result == "detected"
    assert loaded.action_taken is None


def test_monitor_batch_persist_failure_returns_stable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FailingMonitorLogStore()
    monitor = IngestMonitor(log_store=store)
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: monitor)

    with _make_client() as client:
        response = client.post(
            "/admin/api/dedup/monitor/logs/batch",
            json={"log_ids": ["log-1"], "action": "merge"},
        )

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.persist_failed"

    loaded = _run(monitor.get_log_by_id("log-1"))
    assert loaded is not None
    assert loaded.result == "detected"
    assert loaded.action_taken is None
