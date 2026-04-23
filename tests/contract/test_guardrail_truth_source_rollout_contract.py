from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_guardrail_targets_module_owns_only_guardrail_classification_domain() -> None:
    source = Path("tools/guardrail_targets.py").read_text(encoding="utf-8")
    assert "CLASSIFICATION_SURFACE_PRECEDENCE" in source
    assert "ACTIVE_GUARDRAIL_DOC_MARKERS" in source
    assert "TYPECHECK_STRICT_TARGETS" not in source
    assert "handling_semantics" not in source


def test_guardrail_registry_does_not_embed_contract_test_file_allowlist() -> None:
    source = Path("tools/guardrail_targets.py").read_text(encoding="utf-8")
    assert "CONTRACT_GUARDRAIL_TESTS" not in source
    assert "test_governance_guardrails_contract.py" not in source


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


def test_guardrail_targets_cli_does_not_promote_docs_without_patch_marker() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.guardrail_targets",
            "classify-changes",
            "--event-name",
            "pull_request",
            "--changed-path",
            "docs/GOVERNANCE_LEDGER.md",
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


def test_guardrail_docs_point_to_registry_and_precedence_instead_of_copying_config() -> None:
    docs = Path("docs/CI_LAYERED_STRATEGY.md").read_text(encoding="utf-8")
    ledger = Path("docs/GOVERNANCE_LEDGER.md").read_text(encoding="utf-8")
    active_text = "\n".join(
        [
            _markdown_section(docs, "### 当前分类词表与累积验证规则"),
            _markdown_section(docs, "## 本地热点治理"),
            _markdown_section(docs, "## 三期对齐锁门"),
            _markdown_section(ledger, "## 当前工程门禁分类词表与累积验证"),
            _markdown_section(ledger, "## strict hotspot bundle"),
            _markdown_section(ledger, "## PR-18：Guardrails 2.0 扩容"),
        ]
    )

    assert "tools/guardrail_targets.py" in active_text
    assert "CLASSIFICATION_SURFACE_PRECEDENCE" in active_text
    assert "回退" in active_text
    assert "owner" in active_text or "ownership" in active_text or "职责" in active_text
    assert "STRICT_HOTSPOT_PATHS = (" not in active_text
    assert "tests/contract/test_governance_guardrails_contract.py" not in active_text
    assert "tests/contract/test_hotspot_guardrails_phase2_contract.py" not in active_text
    assert "tests/contract/test_no_broad_exception_outside_boundaries.py" not in active_text
    assert "test_governance_guardrails_contract.py" not in active_text
    assert "test_hotspot_guardrails_phase2_contract.py" not in active_text
    assert "test_no_broad_exception_outside_boundaries.py" not in active_text
    assert re.search(r"\btest_[a-z0-9_]+_contract\.py\b", active_text) is None
    assert "services/crawler/usecases.py" not in active_text
    assert "integrations/cloud115/client.py" not in active_text


def _markdown_section(content: str, heading: str) -> str:
    anchor = content.index(heading)
    tail = content[anchor:]
    next_heading = tail.find("\n## ", len(heading))
    return tail if next_heading == -1 else tail[:next_heading]
