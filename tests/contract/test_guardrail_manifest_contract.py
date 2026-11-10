from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_guardrail_manifest_exists_and_defines_shared_guardrail_truth_sources() -> None:
    manifest = ROOT / "tools" / "guardrail_manifest.py"
    assert manifest.exists(), "tools/guardrail_manifest.py 必须存在，作为 guardrail 统一 manifest 真相源"

    source = manifest.read_text(encoding="utf-8")

    required_symbols = [
        "STRICT_HOTSPOT_PATHS",
        "CLASSIFICATION_SURFACE_PRECEDENCE",
        "GUARDRAIL_TRUTH_SOURCE_SURFACES",
        "ACTIVE_GUARDRAIL_DOC_MARKERS",
        "CONTRACT_GUARDRAIL_TESTS",
    ]

    missing = [symbol for symbol in required_symbols if symbol not in source]
    assert not missing, f"guardrail manifest 缺少共享真相源字段: {missing}"


def test_guardrail_manifest_is_importable_and_lists_contract_bundle() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            ("from tools.guardrail_manifest import CONTRACT_GUARDRAIL_TESTS;print('|'.join(CONTRACT_GUARDRAIL_TESTS))"),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    targets = [item for item in result.stdout.strip().split("|") if item]
    assert "tests/contract/test_admin_auth_surface_contract.py" in targets
    assert "tests/contract/test_backend_hardening_guardrails.py" in targets
    assert "tests/contract/test_tmdb_hotspot_scorecard_contract.py" in targets
    assert "tests/contract/test_no_broad_exception_outside_boundaries.py" in targets
    assert "tests/contract/test_warn_fail_has_next_steps.py" in targets
    assert "tests/contract/test_test_sources_self_contained_contract.py" in targets


def test_guardrail_manifest_contract_bundle_only_lists_existing_files() -> None:
    from tools.guardrail_manifest import CONTRACT_GUARDRAIL_TESTS

    missing = [target for target in CONTRACT_GUARDRAIL_TESTS if not (ROOT / target).exists()]
    assert missing == []


def test_guardrail_manifest_exports_pr_gate_contract_targets() -> None:
    from tools.guardrail_manifest import iter_pr_gate_contract_targets

    targets = iter_pr_gate_contract_targets()

    assert "tests/contract/test_plan3_alignment_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_admin_api_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_openlist_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_e2e_contract.py" in targets
    assert "tests/contract/test_ci_python_inputs_contract.py" in targets


def test_pr_gate_contract_targets_exclude_retired_ignored_docs_contracts() -> None:
    from tools.guardrail_manifest import iter_pr_gate_contract_targets

    targets = set(iter_pr_gate_contract_targets())
    retired_docs_contracts = {
        "tests/contract/test_backend_fail_open_risk_register.py",
        "tests/contract/test_engineering_guardrails_rollout_contract.py",
        "tests/contract/test_governance_guardrails_contract.py",
        "tests/contract/test_governance_phase_d_contract.py",
        "tests/contract/test_guardrail_truth_source_rollout_contract.py",
        "tests/contract/test_hotspot_guardrails_phase2_contract.py",
    }

    assert targets.isdisjoint(retired_docs_contracts)
