from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_guardrail_manifest_module_owns_only_guardrail_classification_domain() -> None:
    source = Path("tools/guardrail_manifest.py").read_text(encoding="utf-8")
    assert "CLASSIFICATION_SURFACE_PRECEDENCE" in source
    assert "ACTIVE_GUARDRAIL_DOC_MARKERS" in source
    assert "TYPECHECK_STRICT_TARGETS" not in source
    assert "handling_semantics" not in source


def test_guardrail_targets_adapter_does_not_embed_contract_test_file_allowlist() -> None:
    source = Path("tools/guardrail_targets.py").read_text(encoding="utf-8")
    assert "CONTRACT_GUARDRAIL_TESTS" not in source
    assert "test_governance_guardrails_contract.py" not in source


def test_guardrail_manifest_lists_contract_guardrail_bundle() -> None:
    source = Path("tools/guardrail_manifest.py").read_text(encoding="utf-8")
    assert "CONTRACT_GUARDRAIL_TESTS" in source
    assert "test_test_sources_self_contained_contract.py" in source


def test_guardrail_targets_cli_contract_covers_ci_cutover_inputs() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.guardrail_targets",
            "classify-changes",
            "--event-name",
            "pull_request",
            "--changed-path",
            ".github/workflows/ci.yml",
            "--format",
            "json",
            "--include-reasons",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["flags"]["workflow_surface"] is True
    assert payload["reasons"]["workflow_surface"] == [".github/workflows/ci.yml"]


def test_guardrail_targets_cli_keeps_readme_changes_as_docs_only() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.guardrail_targets",
            "classify-changes",
            "--event-name",
            "pull_request",
            "--changed-path",
            "README.md",
            "--format",
            "json",
            "--include-reasons",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["flags"]["docs_only"] is True
    assert payload["flags"]["active_guardrail_docs_surface"] is False
    assert payload["flags"]["guardrail_truth_sources"] is False


def test_guardrail_targets_cli_can_write_github_output_file(tmp_path: Path) -> None:
    output_file = tmp_path / "gh.out"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.guardrail_targets",
            "classify-changes",
            "--event-name",
            "pull_request",
            "--changed-path",
            ".github/workflows/ci.yml",
            "--write-github-output",
            str(output_file),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    text = output_file.read_text(encoding="utf-8")
    assert "workflow_surface=true" in text
