from __future__ import annotations

import json

import pytest

from tests.contract.test_engineering_guardrails_rollout_contract import (
    CI_DOC,
    CI_FULL_BUILD_COMMAND_EDGE_CASES,
    CI_FULL_TESTS_ONLY_ROUTING_CASES,
    CI_WORKFLOW,
    DEV_VERIFY_SCRIPT,
    REQUIRED_GUARDRAIL_SURFACE_OUTPUTS,
    REQUIRED_GUARDRAIL_SURFACE_PATTERNS,
    RUN_GUARDRAILS,
    _ci_full_detect_run_script,
    _detect_run_script,
    _job,
    _load_yaml,
    _named_step,
    _pytest_targets_from_command,
    _run_ci_full_detect_and_build_steps_for_changed_files,
    _run_detect_step_for_changed_files,
    _run_detect_step_for_doc_patch,
)
from tools.guardrail_targets import ACTIVE_GUARDRAIL_DOC_MARKERS

CLI_GUARDRAIL_SURFACE_EXECUTION_CASES = [
    pytest.param(
        {".github/workflows/ci-extra.yml": ("name: old\n", "name: new\n")},
        {
            "docs_only": "false",
            "ci_files": "true",
            "guardrail_truth_sources": "true",
            "workflow_surface": "true",
        },
        id="workflow-surface",
    ),
    pytest.param(
        {".pre-commit-config.yaml": ("repos: []\n", "repos:\n- repo: local\n")},
        {
            "docs_only": "false",
            "ci_files": "true",
            "guardrail_truth_sources": "true",
            "pre_commit_surface": "true",
        },
        id="pre-commit-surface",
    ),
    pytest.param(
        {"tools/check_layering.py": ("def run():\n    return 1\n", "def run():\n    return 2\n")},
        {
            "docs_only": "false",
            "python_code": "true",
            "guardrail_truth_sources": "true",
            "guardrail_script_surface": "true",
        },
        id="check-layering-surface",
    ),
    pytest.param(
        {"tools/check_modularity.py": ("def run():\n    return 1\n", "def run():\n    return 2\n")},
        {
            "docs_only": "false",
            "python_code": "true",
            "guardrail_truth_sources": "true",
            "guardrail_script_surface": "true",
        },
        id="check-modularity-surface",
    ),
    pytest.param(
        {
            "tools/scan_swallowed_exceptions.py": (
                "def run():\n    return 1\n",
                "def run():\n    return 2\n",
            )
        },
        {
            "docs_only": "false",
            "python_code": "true",
            "guardrail_truth_sources": "true",
            "guardrail_script_surface": "true",
        },
        id="scan-swallowed-exceptions-surface",
    ),
    pytest.param(
        {"tools/baselines/check_layering.txt": ("old\n", "new\n")},
        {
            "docs_only": "false",
            "guardrail_truth_sources": "true",
            "baseline_surface": "true",
        },
        id="baseline-surface",
    ),
    pytest.param(
        {
            "tests/contract/test_task2_surface_contract.py": (
                "def test_surface():\n    assert True\n",
                "def test_surface():\n    assert 1 == 1\n",
            )
        },
        {
            "docs_only": "false",
            "python_code": "true",
            "guardrail_truth_sources": "true",
            "contract_surface": "true",
        },
        id="contract-surface",
    ),
    *[
        pytest.param(
            {doc_path: ("普通说明：这里先放一段背景。\n", f"普通说明：这里先放一段背景。\n{markers[0]}\n")},
            {
                "docs_only": "false",
                "guardrail_truth_sources": "true",
                "active_guardrail_docs_surface": "true",
            },
            id=f"{doc_path}-active-docs-surface",
        )
        for doc_path, markers in ACTIVE_GUARDRAIL_DOC_MARKERS.items()
    ],
]

ACTIVE_DOC_GENERIC_CASES = [
    pytest.param(
        doc_path,
        "普通说明：这里先放一段背景。\n",
        "普通说明：这里先放一段背景。\n这里是普通补充说明，不触碰受控 marker。\n",
        id=f"{doc_path}-generic-doc-change",
    )
    for doc_path in ACTIVE_GUARDRAIL_DOC_MARKERS
]

ACTIVE_DOC_MARKER_CASES = [
    pytest.param(
        doc_path,
        "普通说明：这里先放一段背景。\n",
        f"普通说明：这里先放一段背景。\n{marker}\n",
        id=f"{doc_path}-{index}",
    )
    for doc_path, markers in ACTIVE_GUARDRAIL_DOC_MARKERS.items()
    for index, marker in enumerate(markers)
]


def test_pr_gate_detect_step_publishes_guardrail_surface_outputs() -> None:
    outputs = _job(_load_yaml(CI_WORKFLOW), "changes")["outputs"]
    missing = [name for name in REQUIRED_GUARDRAIL_SURFACE_OUTPUTS if name not in outputs]
    assert not missing, missing


def test_pr_gate_detect_step_delegates_guardrail_surface_registry_to_cli() -> None:
    run_script = _detect_run_script()

    assert "python -m tools.guardrail_targets classify-changes" in run_script
    assert '--write-github-output "$GITHUB_OUTPUT"' in run_script
    assert "_legacy_detect_changes_for_shadow_compare" not in run_script
    assert "GUARDRAIL_TRUTH_SOURCE_SURFACES" not in run_script
    assert "ACTIVE_GUARDRAIL_DOC_MARKERS" not in run_script

    copied_patterns = [pattern for pattern in REQUIRED_GUARDRAIL_SURFACE_PATTERNS if pattern in run_script]
    assert not copied_patterns, copied_patterns


def test_pr_gate_detect_step_retires_inline_active_doc_marker_matching() -> None:
    run_script = _detect_run_script()

    assert "mark_guardrail_truth_source_from_doc_patch" not in run_script
    assert "grep -Fqx" not in run_script
    copied_markers = [marker for markers in ACTIVE_GUARDRAIL_DOC_MARKERS.values() for marker in markers if marker in run_script]
    assert not copied_markers, copied_markers


def test_ci_full_detect_step_delegates_change_planning_to_guardrail_targets_cli() -> None:
    run_script = _ci_full_detect_run_script()

    assert "python -m tools.guardrail_targets plan-main-full" in run_script
    assert '--write-github-output "$GITHUB_OUTPUT"' in run_script
    assert "git diff --name-only" not in run_script
    assert 'case "$f" in' not in run_script
    assert "docs/*|*.md" not in run_script
    assert ".github/*" not in run_script
    assert "tests/*" not in run_script

    copied_patterns = [pattern for pattern in REQUIRED_GUARDRAIL_SURFACE_PATTERNS if pattern in run_script]
    assert not copied_patterns, copied_patterns


@pytest.mark.parametrize(("doc_path", "base_text", "head_text"), ACTIVE_DOC_GENERIC_CASES)
def test_pr_gate_detect_step_keeps_docs_only_for_generic_active_doc_terms(
    doc_path: str,
    base_text: str,
    head_text: str,
) -> None:
    result, outputs = _run_detect_step_for_doc_patch(doc_path, base_text, head_text)

    assert result.returncode == 0, result.stderr or result.stdout
    assert outputs["docs_only"] == "true"
    assert outputs["guardrail_truth_sources"] == "false"


@pytest.mark.parametrize(("doc_path", "base_text", "head_text"), ACTIVE_DOC_MARKER_CASES)
def test_pr_gate_detect_step_upgrades_registry_active_doc_markers_to_truth_sources(
    doc_path: str,
    base_text: str,
    head_text: str,
) -> None:
    result, outputs = _run_detect_step_for_doc_patch(doc_path, base_text, head_text)

    assert result.returncode == 0, result.stderr or result.stdout
    assert outputs["docs_only"] == "false"
    assert outputs["guardrail_truth_sources"] == "true"


@pytest.mark.parametrize(("file_changes", "expected_outputs"), CLI_GUARDRAIL_SURFACE_EXECUTION_CASES)
def test_pr_gate_detect_step_marks_guardrail_truth_source_surfaces(
    file_changes: dict[str, tuple[str, str]],
    expected_outputs: dict[str, str],
) -> None:
    result, outputs = _run_detect_step_for_changed_files(file_changes)

    assert result.returncode == 0, result.stderr or result.stdout

    for key, expected in expected_outputs.items():
        assert outputs[key] == expected, (key, expected, outputs)

    for key in REQUIRED_GUARDRAIL_SURFACE_OUTPUTS:
        if key not in expected_outputs:
            assert outputs[key] == "false", (key, outputs)


def test_pr_gate_contract_step_includes_engineering_rollout_contract() -> None:
    run_script = _named_step(
        _job(_load_yaml(CI_WORKFLOW), "tests_fast"),
        "Run contract guardrail tests (PR gate)",
    )["run"]
    scripts = json.loads((CI_WORKFLOW.parents[2] / "package.json").read_text(encoding="utf-8"))["scripts"]

    assert "python -m tools.guardrail_targets pr-gate-contract" in run_script
    assert "tools.guardrail_targets pr-gate-contract" in scripts["pr:gate:contract"]


def test_local_verify_entry_uses_repo_python_312_and_local_guardrails_mode() -> None:
    assert DEV_VERIFY_SCRIPT.exists(), DEV_VERIFY_SCRIPT
    script = DEV_VERIFY_SCRIPT.read_text(encoding="utf-8")

    assert "./.venv/bin/python3.12" in script
    assert 'git -C "$ROOT_DIR" rev-parse --git-common-dir' in script
    assert "../../.venv/bin/python3.12" not in script
    assert 'PYTHONPATH=. "$PY" -m tools.run_guardrails --mode local' in script


def test_ci_strategy_doc_mentions_single_local_verify_entry() -> None:
    text = CI_DOC.read_text(encoding="utf-8")

    assert "scripts/dev_verify.sh" in text
    assert "单一本地验证入口" in text


def test_run_guardrails_usage_documents_repo_local_python312_entry() -> None:
    text = RUN_GUARDRAILS.read_text(encoding="utf-8")

    assert "bash scripts/dev_verify.sh" in text
    assert "PYTHONPATH=. ./.venv/bin/python3.12 -m tools.run_guardrails --mode local" in text
    assert "python -m tools.run_guardrails --mode local" not in text


def test_package_json_exposes_single_local_pr_gate_entry() -> None:
    scripts = json.loads((CI_WORKFLOW.parents[2] / "package.json").read_text(encoding="utf-8"))["scripts"]

    assert "pr:gate" in scripts
    assert "pr:gate:clean" in scripts
    assert "tools.guardrail_targets pr-gate" in scripts["pr:gate"]
    assert "npm run pr:gate" in scripts["pr:gate:clean"]
    assert "npm run clean" in scripts["pr:gate:clean"]


@pytest.mark.parametrize(
    ("file_changes", "expected_outputs", "expected_targets"),
    CI_FULL_TESTS_ONLY_ROUTING_CASES,
)
def test_ci_full_routes_tests_only_changes_to_the_correct_suite(
    file_changes: dict[str, tuple[str, str]],
    expected_outputs: dict[str, str],
    expected_targets: list[str],
) -> None:
    detect_result, outputs, plan_result, plan_outputs = _run_ci_full_detect_and_build_steps_for_changed_files(file_changes)

    assert detect_result.returncode == 0, detect_result.stderr or detect_result.stdout

    for key, expected in expected_outputs.items():
        assert outputs[key] == expected, (key, expected, outputs)

    assert plan_result.returncode == 0, plan_result.stderr or plan_result.stdout
    assert "cmd" in plan_outputs, plan_outputs
    assert "cmd_strict" in plan_outputs, plan_outputs

    cmd_targets = _pytest_targets_from_command(plan_outputs["cmd"])
    strict_targets = _pytest_targets_from_command(plan_outputs["cmd_strict"])

    assert cmd_targets == expected_targets, (cmd_targets, expected_targets, plan_outputs["cmd"])
    assert strict_targets == expected_targets, (
        strict_targets,
        expected_targets,
        plan_outputs["cmd_strict"],
    )


@pytest.mark.parametrize(
    ("file_changes", "expected_outputs", "expected_targets", "forbidden_targets"),
    CI_FULL_BUILD_COMMAND_EDGE_CASES,
)
def test_ci_full_build_command_handles_mixed_and_helper_root_level_files(
    file_changes: dict[str, tuple[str, str]],
    expected_outputs: dict[str, str],
    expected_targets: list[str],
    forbidden_targets: list[str],
) -> None:
    detect_result, outputs, plan_result, plan_outputs = _run_ci_full_detect_and_build_steps_for_changed_files(file_changes)

    assert detect_result.returncode == 0, detect_result.stderr or detect_result.stdout
    for key, expected in expected_outputs.items():
        assert outputs[key] == expected, (key, expected, outputs)

    assert plan_result.returncode == 0, plan_result.stderr or plan_result.stdout

    for command_key in ("cmd", "cmd_strict"):
        command = plan_outputs[command_key]
        targets = _pytest_targets_from_command(command)
        assert targets == expected_targets, (command_key, targets, expected_targets, command)
        for forbidden in forbidden_targets:
            assert forbidden not in targets, (command_key, forbidden, targets, command)
