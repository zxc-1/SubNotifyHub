from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOVERNANCE_LEDGER = ROOT / "docs" / "GOVERNANCE_LEDGER.md"
CI_LAYERED_STRATEGY = ROOT / "docs" / "CI_LAYERED_STRATEGY.md"
EXCEPTION_HANDLING = ROOT / "docs" / "EXCEPTION_HANDLING.md"


R4B_ID = "plan-r4b-tg-entry-exception-policy"
R4B_TARGETS = (
    "tg_bot/app/dispatch_message.py",
    "tg_bot/app/parse_urls.py",
    "tg_bot/common/parser_share.py",
)
R4B_SHARED_TRUTH_SOURCES = (
    "tests/contract/test_no_broad_exception_outside_boundaries.py",
    "docs/GOVERNANCE_LEDGER.md",
    "docs/CI_LAYERED_STRATEGY.md",
    "docs/EXCEPTION_HANDLING.md",
    "tools/baselines/broad_exception_paths.txt",
    "tools/guardrail_targets.py",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_r4b_governance_ledger_records_r1_handoff_and_shared_write_set() -> None:
    text = _read(GOVERNANCE_LEDGER)

    assert "plan-tg-entry-chain-r1-root-cure" in text
    assert "R1 Task 1-6 已完成" in text
    assert R4B_ID in text
    assert "R1 已 handoff" in text
    assert "baseline gap" in text
    assert "dispatch_message.py 与 parse_urls.py 原始 baseline gap" in text
    assert "parse_urls.py 纳入 broad-exception baseline 扫描面" in text
    assert "parser_share.py 已在 baseline 扫描面" in text

    for target in R4B_TARGETS:
        assert target in text
    for truth_source in R4B_SHARED_TRUTH_SOURCES:
        assert truth_source in text


def test_r4b_ci_strategy_declares_serial_truth_source_gate() -> None:
    text = _read(CI_LAYERED_STRATEGY)

    assert R4B_ID in text
    assert "R4B TG Entry Exception Policy" in text
    assert "串行回写" in text
    assert "R1 已 handoff" in text
    assert "dispatch_message.py 与 parse_urls.py` 的原始 baseline gap" in text
    assert "parse_urls.py` 纳入 broad-exception baseline 扫描面" in text

    for target in R4B_TARGETS:
        assert target in text
    for truth_source in R4B_SHARED_TRUTH_SOURCES:
        assert truth_source in text


def test_r4b_exception_policy_doc_marks_target_policy_tiers() -> None:
    text = _read(EXCEPTION_HANDLING)

    assert R4B_ID in text
    assert "TG 入口消息分发=degrade-with-log / best-effort / fail-fast 分档" in text
    assert "URL 解析入口=degrade-with-log" in text
    assert "分享链接解析兼容=degrade-with-log" in text
    assert "dispatch_message.py 与 parse_urls.py 原始 broad-exception baseline gap" in text
    assert "parse_urls.py 纳入 broad-exception baseline 扫描面" in text

    for target in R4B_TARGETS:
        assert target in text
