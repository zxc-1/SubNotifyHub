from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOVERNANCE_LEDGER = ROOT / "docs" / "GOVERNANCE_LEDGER.md"
EXCEPTION_HANDLING = ROOT / "docs" / "EXCEPTION_HANDLING.md"
BASELINE = ROOT / "tools" / "baselines" / "broad_exception_paths.txt"
NO_BROAD_EXCEPTION_CONTRACT = ROOT / "tests" / "contract" / "test_no_broad_exception_outside_boundaries.py"


R4D_ID = "plan-r4d-dashboard-sqlite-exception-policy"
R4D_TARGETS = (
    "services/dashboard/usecases.py",
    "core/services/dashboard_health.py",
    "crawler/db/sqlite.py",
)
R4D_SHARED_TRUTH_SOURCES = (
    "tests/contract/test_no_broad_exception_outside_boundaries.py",
    "docs/GOVERNANCE_LEDGER.md",
    "docs/CI_LAYERED_STRATEGY.md",
    "docs/EXCEPTION_HANDLING.md",
    "tools/baselines/broad_exception_paths.txt",
    "tools/guardrail_targets.py",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_r4d_governance_ledger_records_r3_handoff_and_baseline_gap() -> None:
    text = _read(GOVERNANCE_LEDGER)

    assert R4D_ID in text
    assert "R3 已 handoff" in text
    assert "dashboard_health.py 已完成 R3 owner contract" in text
    assert "dashboard_health.py 与 crawler/db/sqlite.py 原始 broad-exception baseline gap" in text
    assert "dashboard_health.py 与 crawler/db/sqlite.py 纳入 broad-exception baseline 扫描面" in text

    for target in R4D_TARGETS:
        assert target in text
    for truth_source in R4D_SHARED_TRUTH_SOURCES:
        assert truth_source in text


def test_r4d_exception_policy_doc_marks_dashboard_sqlite_tiers() -> None:
    text = _read(EXCEPTION_HANDLING)

    assert R4D_ID in text
    assert "Dashboard 聚合=best-effort / degrade-with-log 分档" in text
    assert "Dashboard health=degrade-with-log" in text
    assert "SQLite adapter=fail-fast / best-effort / cleanup-rethrow 分档" in text
    assert "dashboard_health.py 与 crawler/db/sqlite.py 原始 broad-exception baseline gap" in text
    assert "dashboard_health.py 与 crawler/db/sqlite.py 纳入 broad-exception baseline 扫描面" in text

    for target in R4D_TARGETS:
        assert target in text


def test_r4d_dashboard_health_and_sqlite_are_scanned_by_broad_exception_contract() -> None:
    baseline = _read(BASELINE)
    contract = _read(NO_BROAD_EXCEPTION_CONTRACT)

    assert "services/dashboard/usecases.py::get_services" in baseline
    assert 'Path("core/services/dashboard_health.py")' in contract
    assert 'Path("crawler/db/sqlite.py")' in contract
    assert "core/services/dashboard_health.py::_check_emby" in baseline
    assert "crawler/db/sqlite.py::_ensure_sqlite_capabilities" in baseline
