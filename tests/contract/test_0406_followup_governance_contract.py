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
        "**Approval record:** `task-5-cloak-backend-failure-semantics`",
        "**Approval record:** `task-6-cloak-backend-entry-thinning`",
        "**Approval record:** `task-9-exception-runtime-template`",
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


def test_0406_followup_task14_exception_record_keeps_governance_evidence_fields() -> None:
    content = _read(GOVERNANCE_LEDGER)

    required = [
        "### task-14-dashboard-degraded-path",
        "- approval type: `standalone Task 14 exception`",
        "- approved by: `用户（当前线程 owner）`",
        "- approval date: `2026-04-07`",
        (
            "- evidence link: `当前线程内，review 已指出 Task 14 缺少 Gate C 证明链；"
            "用户随后明确要求“解决以上三个问题”，据此补齐 standalone Task 14 exception 台账，"
            "作为 dashboard degraded-path 收口的可追溯依据。`"
        ),
    ]

    missing = [marker for marker in required if marker not in content]
    assert not missing, f"Task 14 例外记录缺少硬性治理字段: {missing}"
