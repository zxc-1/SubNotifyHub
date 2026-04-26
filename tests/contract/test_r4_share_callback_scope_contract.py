from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOVERNANCE_LEDGER = ROOT / "docs" / "GOVERNANCE_LEDGER.md"
EXCEPTION_HANDLING = ROOT / "docs" / "EXCEPTION_HANDLING.md"
BASELINE = ROOT / "tools" / "baselines" / "broad_exception_paths.txt"
NO_BROAD_EXCEPTION_CONTRACT = ROOT / "tests" / "contract" / "test_no_broad_exception_outside_boundaries.py"


R4C_ID = "plan-r4c-share-resolver-callback-exception-policy"
R4C_TARGETS = (
    "application/usecases/share_resolver/pre_resolve.py",
    "tg_bot/features/share/callbacks.py",
)
R4C_SHARED_TRUTH_SOURCES = (
    "tests/contract/test_no_broad_exception_outside_boundaries.py",
    "docs/GOVERNANCE_LEDGER.md",
    "docs/CI_LAYERED_STRATEGY.md",
    "docs/EXCEPTION_HANDLING.md",
    "tools/baselines/broad_exception_paths.txt",
    "tools/guardrail_targets.py",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_r4c_governance_ledger_records_r3_handoff_and_callback_baseline_gap() -> None:
    text = _read(GOVERNANCE_LEDGER)

    assert R4C_ID in text
    assert "R3 已 handoff" in text
    assert "pre_resolve.py 已完成 R3 owner contract" in text
    assert "callbacks.py 原始 broad-exception baseline gap" in text
    assert "callbacks.py 纳入 broad-exception baseline 扫描面" in text

    for target in R4C_TARGETS:
        assert target in text
    for truth_source in R4C_SHARED_TRUTH_SOURCES:
        assert truth_source in text


def test_r4c_exception_policy_doc_marks_share_resolver_callback_tiers() -> None:
    text = _read(EXCEPTION_HANDLING)

    assert R4C_ID in text
    assert "Share resolver pre-resolve=degrade-with-log / fail-fast 分档" in text
    assert "TG 分享回调=best-effort / degrade-with-log / fail-fast 分档" in text
    assert "callbacks.py 原始 broad-exception baseline gap" in text
    assert "callbacks.py 纳入 broad-exception baseline 扫描面" in text

    for target in R4C_TARGETS:
        assert target in text


def test_r4c_callbacks_baseline_gap_is_visible_before_rollout_completion() -> None:
    baseline = _read(BASELINE)
    contract = _read(NO_BROAD_EXCEPTION_CONTRACT)

    assert "application/usecases/share_resolver/pre_resolve.py::_resolve_from_weak_cache" in baseline
    assert "application/usecases/share_resolver/pre_resolve.py::_resolve_from_series_cache" in baseline
    assert 'Path("tg_bot/features/share/callbacks.py")' in contract
    assert "tg_bot/features/share/callbacks.py::_share_pick_commit_job" in baseline
