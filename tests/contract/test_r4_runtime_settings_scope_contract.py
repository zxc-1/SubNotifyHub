from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAN_PATH = ROOT / "docs/superpowers/plans/2026-04-24-r4a-runtime-settings-exception-policy-rollout.md"
LEDGER_PATH = ROOT / "docs/GOVERNANCE_LEDGER.md"
CI_PATH = ROOT / "docs/CI_LAYERED_STRATEGY.md"
EXCEPTION_DOC_PATH = ROOT / "docs/EXCEPTION_HANDLING.md"


def test_r4a_plan_and_truth_sources_mark_runtime_settings_done() -> None:
    plan_text = PLAN_PATH.read_text(encoding="utf-8")
    ledger_text = LEDGER_PATH.read_text(encoding="utf-8")
    ci_text = CI_PATH.read_text(encoding="utf-8")

    assert "状态：`done`" in plan_text
    assert "plan-r4a-runtime-settings-exception-policy" in ledger_text
    assert "R4A Runtime Settings Exception Policy" in ci_text
    assert "R4A 已完成 runtime/settings exception policy 分档" in ledger_text


def test_r4a_exception_policy_doc_declares_runtime_settings_tiers() -> None:
    text = EXCEPTION_DOC_PATH.read_text(encoding="utf-8")

    assert "plan-r4a-runtime-settings-exception-policy" in text
    assert "runtime/settings=fail-fast/degrade-with-log/best-effort" in text
    assert "settings snapshot load=fail-fast" in text
    assert "runtime hot apply=degrade-with-log" in text
    assert "rollback reload=best-effort" in text
