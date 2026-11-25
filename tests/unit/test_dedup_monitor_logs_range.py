from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models import MonitorLog
from services.dedup.services.ingest_monitor import IngestMonitor


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _make_log(log_id: str, timestamp: str) -> MonitorLog:
    return MonitorLog(
        log_id=log_id,
        timestamp=timestamp,
        file_path=f"/movies/{log_id}.mkv",
        file_name=f"{log_id}.mkv",
        result="detected",
    )


def _ago(**delta: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).replace(microsecond=0).isoformat()


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


def _seeded_monitor() -> IngestMonitor:
    monitor = IngestMonitor()
    monitor._logs = [
        _make_log("d40", _ago(days=40)),
        _make_log("h1", _ago(hours=1)),
        _make_log("d3", _ago(days=3)),
        _make_log("h3", _ago(hours=3)),
        _make_log("d10", _ago(days=10)),
        _make_log("h2", _ago(hours=2)),
        _make_log("bad-ts", "not-a-timestamp"),
    ]
    return monitor


def test_get_log_page_filters_window_before_limit_and_counts_before_truncation() -> None:
    monitor = IngestMonitor()
    monitor._logs = [
        _make_log("old", "2026-01-01T00:00:00+00:00"),
        _make_log("edge", "2026-01-02T00:00:00+00:00"),
        _make_log("newer", "2026-01-03T00:00:00+00:00"),
        _make_log("newest", "2026-01-04T00:00:00+00:00"),
        _make_log("bad-ts", "not-a-timestamp"),
    ]

    logs, total = _run(monitor.get_log_page(limit=2, since=datetime(2026, 1, 2, tzinfo=timezone.utc)))

    # 时间窗下界含边界；先过滤再截断，total 是截断前的过滤结果数；无法解析时间的日志不落入任何时间窗。
    assert [log.log_id for log in logs] == ["newest", "newer"]
    assert total == 3


def test_get_log_page_normalizes_offsets_with_the_sort_key_rules() -> None:
    monitor = IngestMonitor()
    monitor._logs = [
        # 2026-01-01T03:00Z，晚于下界 02:00Z
        _make_log("offset-inside", "2025-12-31T22:00:00-05:00"),
        # 2026-01-01T01:00Z，早于下界
        _make_log("utc-outside", "2026-01-01T01:00:00+00:00"),
    ]

    logs, total = _run(monitor.get_log_page(limit=10, since=datetime(2026, 1, 1, 10, 0, tzinfo=timezone(timedelta(hours=8)))))

    assert [log.log_id for log in logs] == ["offset-inside"]
    assert total == 1


def test_get_log_page_without_since_matches_get_logs() -> None:
    monitor = _seeded_monitor()

    logs, total = _run(monitor.get_log_page(limit=3))

    assert [log.log_id for log in logs] == [log.log_id for log in _run(monitor.get_logs(limit=3))]
    assert total == 7


@pytest.mark.parametrize(
    ("time_range", "expected_ids", "expected_total"),
    [
        ("24h", ["h1", "h2"], 3),
        ("7d", ["h1", "h2"], 4),
        ("30d", ["h1", "h2"], 5),
    ],
)
def test_monitor_logs_range_filters_window_before_limit(
    monkeypatch: pytest.MonkeyPatch,
    time_range: str,
    expected_ids: list[str],
    expected_total: int,
) -> None:
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", _seeded_monitor)

    with _make_client() as client:
        response = client.get(f"/admin/api/dedup/monitor/logs?range={time_range}&limit=2")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert [log["log_id"] for log in data["logs"]] == expected_ids
    assert data["total_count"] == expected_total


def test_monitor_logs_without_range_returns_all_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dedup_module, "get_ingest_monitor", _seeded_monitor)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/monitor/logs?limit=50")
        truncated = client.get("/admin/api/dedup/monitor/logs?limit=2")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert [log["log_id"] for log in data["logs"]] == ["h1", "h2", "h3", "d3", "d10", "d40", "bad-ts"]
    assert data["total_count"] == 7
    # total_count 是截断前的总数，而不是本次返回的条数。
    truncated_data = truncated.json()["data"]
    assert [log["log_id"] for log in truncated_data["logs"]] == ["h1", "h2"]
    assert truncated_data["total_count"] == 7


@pytest.mark.parametrize("time_range", ["week", "24H", "1d", ""])
def test_monitor_logs_rejects_unknown_range(monkeypatch: pytest.MonkeyPatch, time_range: str) -> None:
    calls: list[object] = []

    class _Monitor:
        async def get_log_page(self, *args: object, **kwargs: object):
            calls.append((args, kwargs))
            return [], 0

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: _Monitor())

    with _make_client() as client:
        response = client.get(f"/admin/api/dedup/monitor/logs?range={time_range}")

    assert response.status_code == 400, response.text
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.invalid_range"
    assert calls == []
