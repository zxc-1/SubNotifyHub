from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"

ACTIVE_DOC_SECTION_MATRIX = {
    "docs/CI_LAYERED_STRATEGY.md": [
        "### 1) PR Gate：`.github/workflows/ci.yml`",
        "## 本地提交护栏",
        "## 本地热点治理",
        "### 2) Main Full：`.github/workflows/ci-full.yml`",
        "### 3) Nightly Regression：`.github/workflows/ci-nightly.yml`",
    ],
    "docs/GOVERNANCE_LEDGER.md": [
        "## strict hotspot bundle",
    ],
}

CONTROLLED_DOC_FALLBACK_MARKERS = {
    "docs/CI_LAYERED_STRATEGY.md": [
        "当前 active",
        "现行",
        "truth source",
    ],
    "docs/GOVERNANCE_LEDGER.md": [
        "当前已生效门禁",
        "现行 PR gate",
        "guardrail truth source",
        "broad-exception baseline",
        "现行例外审批事实",
    ],
}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _load_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(_read(path))


def _workflow_on(workflow: dict[str, Any]) -> dict[str, Any]:
    return workflow.get("on") or workflow.get(True) or {}


def _job(workflow: dict[str, Any], name: str) -> dict[str, Any]:
    return workflow["jobs"][name]


def _named_step(job: dict[str, Any], name: str) -> dict[str, Any]:
    for step in job["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"未找到 step: {name}")


def _detect_step(workflow: dict[str, Any]) -> dict[str, Any]:
    return _named_step(_job(workflow, "changes"), "Detect changed files (no external action)")


def test_pr_gate_does_not_skip_active_guardrail_docs_at_trigger_level() -> None:
    workflow = _load_yaml(CI_WORKFLOW)
    pull_request = _workflow_on(workflow)["pull_request"]
    assert "paths-ignore" not in pull_request


def test_pr_gate_detect_step_marks_active_docs_as_guardrail_truth_sources() -> None:
    run_script = _detect_step(_load_yaml(CI_WORKFLOW))["run"]

    assert "git diff --unified=0" in run_script or "git diff -U0" in run_script

    for path, sections in ACTIVE_DOC_SECTION_MATRIX.items():
        assert path in run_script
        missing_sections = [section for section in sections if section not in run_script]
        assert not missing_sections, (path, missing_sections)

    for path, markers in CONTROLLED_DOC_FALLBACK_MARKERS.items():
        assert any(marker in run_script for marker in markers), path

    assert "guardrail_truth_sources=true" in run_script


def test_pr_gate_contract_step_includes_engineering_rollout_contract() -> None:
    run_script = _named_step(
        _job(_load_yaml(CI_WORKFLOW), "tests_fast"),
        "Run contract guardrail tests (PR gate)",
    )["run"]
    assert "tests/contract/test_engineering_guardrails_rollout_contract.py" in run_script
