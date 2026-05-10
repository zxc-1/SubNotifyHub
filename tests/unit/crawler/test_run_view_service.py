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
    }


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
