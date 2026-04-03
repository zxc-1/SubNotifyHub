from __future__ import annotations

from pathlib import Path

REMOVED_MARKERS = (
    "settings/_legacy_all.py",
    "core/logging_setup.py",
    "notifier/config.py",
)


def _load_active_ledger() -> str:
    return Path("docs/compatibility-debt-ledger.md").read_text(encoding="utf-8")


def _load_findings() -> str:
    return Path("findings.md").read_text(encoding="utf-8")


def _load_progress() -> str:
    return Path("progress.md").read_text(encoding="utf-8")


def test_active_ledger_does_not_re_describe_removed_entries_as_active() -> None:
    """active ledger 主表只应保留仍在治理中的 compat 风险。"""
    active = _load_active_ledger()

    assert "已删除" not in active
    assert "已退场" not in active
    for marker in REMOVED_MARKERS:
        assert marker not in active


def test_docs_governance_records_pr_a1_consistency_boundary() -> None:
    """PR-A1 的 docs consistency 边界必须同步写入台账。"""
    findings = _load_findings()
    progress = _load_progress()

    assert "PR-A1" in findings and "docs consistency" in findings
    assert "PR-A1" in progress and "docs consistency" in progress
