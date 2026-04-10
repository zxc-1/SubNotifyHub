from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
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

UNCONTROLLED_DOC_PATCH_CASES = [
    pytest.param(
        "docs/CI_LAYERED_STRATEGY.md",
        "普通说明：这里先放一段背景。\n",
        "普通说明：这里先放一段背景。\n补一行普通文字，不碰受控章节。\n",
        id="ci-strategy-uncontrolled-text",
    ),
    pytest.param(
        "docs/GOVERNANCE_LEDGER.md",
        "历史台账：这里先放一段背景。\n",
        "历史台账：这里先放一段背景。\n补一行普通说明，不碰现行门禁事实。\n",
        id="governance-ledger-uncontrolled-text",
    ),
]

CONTROLLED_DOC_PATCH_CASES = [
    pytest.param(
        "docs/CI_LAYERED_STRATEGY.md",
        "普通说明：这里先放一段背景。\n",
        "普通说明：这里先放一段背景。\n### 1) PR Gate：`.github/workflows/ci.yml`\n",
        id="ci-strategy-controlled-heading",
    ),
    pytest.param(
        "docs/GOVERNANCE_LEDGER.md",
        "历史台账：这里先放一段背景。\n",
        "历史台账：这里先放一段背景。\n## strict hotspot bundle\n",
        id="governance-ledger-controlled-heading",
    ),
]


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


def _detect_run_script() -> str:
    return _detect_step(_load_yaml(CI_WORKFLOW))["run"]


def _case_branch(run_script: str, path: str) -> str:
    lines = run_script.splitlines()
    branch_lines: list[str] = []
    in_branch = False

    for line in lines:
        if not in_branch:
            if line.strip() == f"{path})":
                in_branch = True
            continue

        if line.strip() == ";;":
            return "\n".join(branch_lines)

        branch_lines.append(line)

    raise AssertionError(f"未找到 case 分支: {path}")


def _function_body(run_script: str, name: str) -> str:
    lines = run_script.splitlines()
    function_lines: list[str] = []
    in_function = False

    for line in lines:
        if not in_function:
            if line.strip() == f"{name}() {{":
                in_function = True
            continue

        if line.strip() == "}":
            return "\n".join(function_lines)

        function_lines.append(line)

    raise AssertionError(f"未找到函数: {name}")


def _patch_hits_controlled_markers(doc_path: str, diff_patch: str) -> bool:
    markers = ACTIVE_DOC_SECTION_MATRIX[doc_path] + CONTROLLED_DOC_FALLBACK_MARKERS[doc_path]
    return any(marker in diff_patch for marker in markers)


def test_pr_gate_does_not_skip_active_guardrail_docs_at_trigger_level() -> None:
    workflow = _load_yaml(CI_WORKFLOW)
    pull_request = _workflow_on(workflow)["pull_request"]
    assert "paths-ignore" not in pull_request


def test_pr_gate_detect_step_binds_active_doc_rules_to_matching_doc_branches() -> None:
    run_script = _detect_run_script()

    assert "git diff --unified=0" in run_script or "git diff -U0" in run_script

    for path, sections in ACTIVE_DOC_SECTION_MATRIX.items():
        branch_body = _case_branch(run_script, path)
        missing_sections = [section for section in sections if section not in branch_body]
        assert not missing_sections, (path, missing_sections)

    for path, markers in CONTROLLED_DOC_FALLBACK_MARKERS.items():
        branch_body = _case_branch(run_script, path)
        missing_markers = [marker for marker in markers if marker not in branch_body]
        assert not missing_markers, (path, missing_markers)


@pytest.mark.parametrize(("doc_path", "base_text", "head_text"), UNCONTROLLED_DOC_PATCH_CASES)
def test_pr_gate_detect_step_treats_no_marker_match_as_normal_branch(
    doc_path: str,
    base_text: str,
    head_text: str,
) -> None:
    run_script = _detect_run_script()
    branch_body = _case_branch(run_script, doc_path)
    helper_body = _function_body(run_script, "mark_guardrail_truth_source_from_doc_patch")

    assert 'mark_guardrail_truth_source_from_doc_patch "$f"' in branch_body, doc_path
    assert "return 1" not in helper_body
    assert "return 0" in helper_body
    assert _patch_hits_controlled_markers(doc_path, head_text.removeprefix(base_text)) is False


@pytest.mark.parametrize(("doc_path", "base_text", "head_text"), CONTROLLED_DOC_PATCH_CASES)
def test_pr_gate_detect_step_upgrades_only_controlled_doc_sections_to_guardrail_truth_sources(
    doc_path: str,
    base_text: str,
    head_text: str,
) -> None:
    diff_patch = head_text.removeprefix(base_text)
    assert _patch_hits_controlled_markers(doc_path, diff_patch) is True


def test_pr_gate_contract_step_includes_engineering_rollout_contract() -> None:
    run_script = _named_step(
        _job(_load_yaml(CI_WORKFLOW), "tests_fast"),
        "Run contract guardrail tests (PR gate)",
    )["run"]
    assert "tests/contract/test_engineering_guardrails_rollout_contract.py" in run_script
