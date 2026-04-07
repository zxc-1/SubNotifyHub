from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROLLOUT_PLAN = PROJECT_ROOT / "docs" / "superpowers" / "plans" / "2026-04-06-hotspot-governance-rollout.md"
GOVERNANCE_LEDGER = PROJECT_ROOT / "docs" / "GOVERNANCE_LEDGER.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_0406_followup_plan_backfills_all_active_approval_record_titles() -> None:
    content = _read(ROLLOUT_PLAN)

    required = [
        "**Approval record:** `task-3-share-entry-workflow`",
        "**Approval record:** `task-4-share-entry-owner`",
        "**Approval record:** `task-7-cloud115-offline-submit`",
        "**Approval record:** `task-8-dispatcher-entry-thinning`",
        "**Approval record:** `task-11-mediahelp-workflow-lock`",
        "**Approval record:** `task-12-tmdb-detail-budget`",
        "**Approval record:** `task-13-tmdb-payload-contract`",
        "**Approval record:** `task-14-dashboard-degraded-path`",
        "**Approval record:** `task-15-hdhive-checkin-split`",
        "**Approval record:** `task-16-logging-fail-open-diagnostics`",
    ]

    missing = [marker for marker in required if marker not in content]
    assert not missing, f"0406 rollout plan 还缺 approval record 回填: {missing}"


def test_0406_followup_ledger_contains_task14_dashboard_exception_record() -> None:
    content = _read(GOVERNANCE_LEDGER)

    required = [
        "### task-14-dashboard-degraded-path",
        "standalone Task 14 exception",
        "services/dashboard/usecases.py",
        "tests/unit/test_dashboard_services_usecase.py",
        "tests/unit/test_dashboard_stats_usecase.py",
        "tests/unit/test_dashboard_chart_usecase.py",
    ]

    missing = [marker for marker in required if marker not in content]
    assert not missing, f"GOVERNANCE_LEDGER 缺少 Task 14 dashboard 例外记录: {missing}"
