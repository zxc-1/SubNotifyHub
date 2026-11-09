from __future__ import annotations

from services.crawler.run_view_service import (
    build_live_run_payload,
    build_task_run_view,
    summary_saved,
)


def test_build_task_run_view_maps_enabled_no_runs_to_ready_status() -> None:
    view = build_task_run_view(enabled=True, runs=[])

    assert view.run_status == "never"
    assert view.health_status == "ready"
    assert view.last_ok is True
    assert view.last_count == 0
    assert view.spark == [0, 0, 0, 0, 0, 0, 0]


def test_build_task_run_view_maps_unknown_status_to_ready_status() -> None:
    view = build_task_run_view(enabled=True, runs=[{"status": "mystery", "summary": {"saved": 4}}])

    assert view.run_status == "mystery"
    assert view.health_status == "ready"
    assert view.last_ok is True
    assert view.last_count == 4


def test_summary_saved_tolerates_dirty_saved_values() -> None:
    assert summary_saved({"saved": "N/A"}) == 0
    assert summary_saved('{"saved": "?"}') == 0
    assert summary_saved('{"saved": 7}') == 7


def test_build_live_run_payload_tolerates_dirty_numeric_summary() -> None:
    payload = build_live_run_payload(
        {
            "plan_id": "p-1",
            "plan_name": "计划 A",
            "source": "sehuatang",
            "section": "亚洲无码",
            "summary": {
                "jobs_total": "N/A",
                "jobs_pending": "?",
                "jobs_running": None,
            },
        }
    )

    assert payload == {
        "plan_id": "p-1",
        "plan_name": "计划 A",
        "source": "sehuatang",
        "section": "亚洲无码",
        "runStatus": "running",
        "healthStatus": "running",
        "progress_text": "",
        "progress_pct": 0,
        "jobs_total": 0,
        "jobs_running": 0,
        "jobs_failed": 0,
        "saved": 0,
        "started_ms": None,
    }


def test_build_live_run_payload_reports_job_counts_saved_and_start_time() -> None:
    """任务页「正在抓取」要显示本次已入库、失败作业数和已运行时长：汇总在每个作业结束时刷新。"""
    payload = build_live_run_payload(
        {
            "plan_id": "p-2",
            "plan_name": "计划 B",
            "source": "x1080x",
            "section": "",
            "started_at": "2026-11-09 08:00:00",
            "summary": {
                "jobs_total": 12,
                "jobs_pending": 4,
                "jobs_running": 1,
                "jobs_done": 6,
                "jobs_failed": 1,
                "saved": 37,
            },
        }
    )

    assert payload is not None
    assert payload["progress_text"] == "7 / 12"
    assert payload["progress_pct"] == 58
    assert payload["jobs_total"] == 12
    assert payload["jobs_running"] == 1
    assert payload["jobs_failed"] == 1
    assert payload["saved"] == 37
    # SQLite 的 CURRENT_TIMESTAMP 是不带时区的 UTC
    assert payload["started_ms"] == 1794211200000


def test_build_task_run_view_places_single_run_at_rightmost_spark_slot() -> None:
    view = build_task_run_view(
        enabled=True,
        runs=[
            {
                "status": "success",
                "started_at": "2026-05-06T14:58:29Z",
                "summary": {"saved": 5},
            }
        ],
    )

    assert view.spark == [0, 0, 0, 0, 0, 0, 5]


def test_build_task_run_view_orders_three_runs_from_oldest_to_latest() -> None:
    view = build_task_run_view(
        enabled=True,
        runs=[
            {
                "status": "success",
                "started_at": "2026-05-06T14:58:29Z",
                "summary": {"saved": 7},
            },
            {
                "status": "success",
                "started_at": "2026-05-06T13:58:29Z",
                "summary": {"saved": 4},
            },
            {
                "status": "success",
                "started_at": "2026-05-06T12:58:29Z",
                "summary": {"saved": 2},
            },
        ],
    )

    assert view.spark == [0, 0, 0, 0, 2, 4, 7]
