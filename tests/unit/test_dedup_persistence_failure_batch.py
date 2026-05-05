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
