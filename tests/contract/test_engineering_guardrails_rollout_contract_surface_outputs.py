from __future__ import annotations

import pytest

from tests.contract.test_engineering_guardrails_rollout_contract import (
    ACTIVE_DOC_SECTION_MATRIX,
    CI_DOC,
    CI_FULL_BUILD_COMMAND_EDGE_CASES,
    CI_FULL_TESTS_ONLY_ROUTING_CASES,
    CI_WORKFLOW,
    CONTROLLED_DOC_FALLBACK_MARKERS,
    CONTROLLED_DOC_PATCH_CASES,
    DEV_VERIFY_SCRIPT,
    GENERIC_FALSE_POSITIVE_CASES,
    GUARDRAIL_SURFACE_EXECUTION_CASES,
    REQUIRED_GUARDRAIL_SURFACE_OUTPUTS,
    REQUIRED_GUARDRAIL_SURFACE_PATTERNS,
    RUN_GUARDRAILS,
    _case_branch,
    _detect_run_script,
    _doc_bound_controlled_markers,
    _function_body,
    _job,
    _load_yaml,
    _named_step,
    _pytest_targets_from_command,
    _read_active_doc,
    _run_ci_full_detect_and_build_steps_for_changed_files,
    _run_detect_step_for_changed_files,
    _run_detect_step_for_doc_patch,
)


def test_pr_gate_detect_step_publishes_guardrail_surface_outputs() -> None:
    outputs = _job(_load_yaml(CI_WORKFLOW), "changes")["outputs"]
    missing = [name for name in REQUIRED_GUARDRAIL_SURFACE_OUTPUTS if name not in outputs]
    assert not missing, missing


def test_pr_gate_detect_step_declares_all_guardrail_truth_source_surfaces() -> None:
    run_script = _detect_run_script()
    missing = [pattern for pattern in REQUIRED_GUARDRAIL_SURFACE_PATTERNS if pattern not in run_script]
    assert not missing, missing


def test_pr_gate_detect_step_uses_exact_changed_lines_for_active_doc_truth_sources() -> None:
    run_script = _detect_run_script()
    helper_body = _function_body(run_script, "mark_guardrail_truth_source_from_doc_patch")

    assert "git diff --unified=0" in helper_body or "git diff -U0" in helper_body
    assert "grep -E '^[+-]'" in helper_body
    assert "grep -Ev '^(---|\\+\\+\\+)'" in helper_body
    assert 'grep -Fqx -- "+$marker"' in helper_body
    assert 'grep -Fqx -- "-$marker"' in helper_body

    for path, sections in ACTIVE_DOC_SECTION_MATRIX.items():
        branch_body = _case_branch(run_script, path)
        missing_sections = [section for section in sections if section not in branch_body]
        assert not missing_sections, (path, missing_sections)

    for path, markers in CONTROLLED_DOC_FALLBACK_MARKERS.items():
        branch_body = _case_branch(run_script, path)
        missing_markers = [marker for marker in markers if marker not in branch_body]
        assert not missing_markers, (path, missing_markers)


def test_active_doc_controlled_markers_stay_bound_to_real_docs_content() -> None:
    for doc_path, markers in _doc_bound_controlled_markers().items():
        doc_body = _read_active_doc(doc_path)
        missing_markers = [marker for marker in markers if marker not in doc_body]
        assert not missing_markers, (doc_path, missing_markers)


@pytest.mark.parametrize(("doc_path", "base_text", "head_text"), GENERIC_FALSE_POSITIVE_CASES)
def test_pr_gate_detect_step_keeps_docs_only_for_generic_active_doc_terms(
    doc_path: str,
    base_text: str,
    head_text: str,
) -> None:
    result, outputs = _run_detect_step_for_doc_patch(doc_path, base_text, head_text)

    assert result.returncode == 0, result.stderr or result.stdout
    assert outputs["docs_only"] == "true"
    assert outputs["guardrail_truth_sources"] == "false"


@pytest.mark.parametrize(("doc_path", "base_text", "head_text"), CONTROLLED_DOC_PATCH_CASES)
def test_pr_gate_detect_step_upgrades_controlled_active_doc_changes_to_truth_sources(
    doc_path: str,
    base_text: str,
    head_text: str,
) -> None:
    result, outputs = _run_detect_step_for_doc_patch(doc_path, base_text, head_text)

    assert result.returncode == 0, result.stderr or result.stdout
    assert outputs["docs_only"] == "false"
    assert outputs["guardrail_truth_sources"] == "true"


@pytest.mark.parametrize(("file_changes", "expected_outputs"), GUARDRAIL_SURFACE_EXECUTION_CASES)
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
    assert "tests/contract/test_engineering_guardrails_rollout_contract.py" in run_script


def test_local_verify_entry_uses_repo_python_312_and_local_guardrails_mode() -> None:
    assert DEV_VERIFY_SCRIPT.exists(), DEV_VERIFY_SCRIPT
    script = DEV_VERIFY_SCRIPT.read_text(encoding="utf-8")

    assert "./.venv/bin/python3.12" in script
    assert "git -C \"$ROOT_DIR\" rev-parse --git-common-dir" in script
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
