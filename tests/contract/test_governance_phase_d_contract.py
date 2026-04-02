from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GOVERNANCE_LEDGER = PROJECT_ROOT / "docs" / "GOVERNANCE_LEDGER.md"
MODULE_STRUCTURE = PROJECT_ROOT / "docs" / "MODULE_STRUCTURE.md"
CI_STRATEGY = PROJECT_ROOT / "docs" / "CI_LAYERED_STRATEGY.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_governance_ledger_records_phase_d_rules() -> None:
    content = _read(GOVERNANCE_LEDGER)

    required = [
        "dead-candidate",
        "verified-dead",
        "remove",
        "scan_results",
        "duplicate_groups",
        "reclaimable_size",
        "summary_json",
    ]

    missing = [item for item in required if item not in content]
    assert not missing, f"治理台账缺少 Phase D 关键规则: {missing}"


def test_module_structure_mentions_scan_store_governance_contract() -> None:
    content = _read(MODULE_STRUCTURE)

    required = [
        "scan_results",
        "duplicate_groups",
        "reclaimable_size",
        "summary_json",
        "test_dedup_scan_store_pr8.py",
        "test_governance_phase_d_contract.py",
    ]

    missing = [item for item in required if item not in content]
    assert not missing, f"模块结构文档缺少 Phase D 内部治理约束: {missing}"


def test_ci_strategy_mentions_phase_d_guardrails() -> None:
    content = _read(CI_STRATEGY)

    required = [
        "test_dedup_scan_store_pr8.py",
        "test_governance_phase_d_contract.py",
        "json_extract(summary_json, ...)",
        "不额外新增平行 CI",
    ]

    missing = [item for item in required if item not in content]
    assert not missing, f"CI 分层策略文档缺少 Phase D 锁门说明: {missing}"
