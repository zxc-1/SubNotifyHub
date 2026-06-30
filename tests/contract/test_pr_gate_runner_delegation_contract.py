from __future__ import annotations

import importlib
from typing import Any

import yaml

from tests.contract.test_engineering_guardrails_rollout_contract import (
    CI_WORKFLOW,
    PRE_COMMIT_CONFIG,
    PROJECT_ROOT,
    _extract_changes_job_detect_script,
    _job,
    _load_yaml,
    _named_step,
    _run_detect_step_for_changed_files,
)


def _local_repo_hooks() -> dict[str, dict[str, Any]]:
    config = _load_yaml(PRE_COMMIT_CONFIG)
    for repo in config["repos"]:
        if repo.get("repo") == "local":
            return {hook["id"]: hook for hook in repo["hooks"]}
    raise AssertionError("未找到 local hooks")


def _step_run(job_name: str, step_name: str) -> str:
    return _named_step(_job(_load_yaml(CI_WORKFLOW), job_name), step_name)["run"]


def _step_names(job_name: str) -> list[str]:
    job = _job(_load_yaml(CI_WORKFLOW), job_name)
    return [step.get("name", "") for step in job["steps"]]


def _assert_pr_gate_lint_stage(step_name: str, stage: str) -> None:
    run_script = _step_run("lint", step_name)

    assert f"python -m tools.guardrail_targets pr-gate-lint --stage {stage}" in run_script


def test_pr_gate_lint_job_delegates_each_stage_to_guardrail_targets_runner() -> None:
    expected = {
        "Ruff": "ruff",
        "Compile sanity": "compile",
        "Ban patterns (static gate)": "ban-patterns",
        "Layering guardrail (baseline mode)": "layering",
        "Modularity guardrail": "modularity",
        "Modularity guardrail (strict hotspots)": "modularity-strict-hotspots",
        "Swallowed exception gate (full scan)": "swallowed-exceptions",
        "Pyright (type gate)": "typecheck",
    }

    for step_name, stage in expected.items():
        _assert_pr_gate_lint_stage(step_name, stage)


def test_pr_gate_test_jobs_delegate_to_guardrail_targets_runner() -> None:
    expected = {
        (
            "tests_fast",
            "Run fast unit tests (STRICT safe_context + STRICT logs)",
        ): "python -m tools.guardrail_targets pr-gate-unit-fast --stage unit-strict",
        ("tests_fast", "Run contract guardrail tests (PR gate)"): "python -m tools.guardrail_targets pr-gate-contract",
        (
            "tests_targeted_integration",
            "Run integration tests (STRICT safe_context + STRICT logs)",
        ): "python -m tools.guardrail_targets pr-gate-targeted-integration --stage integration-strict",
    }

    for (job_name, step_name), command in expected.items():
        assert command in _step_run(job_name, step_name)


def test_pr_gate_test_jobs_drop_redundant_non_strict_runs() -> None:
    """strict 是普通 env 的真超集,PR gate 删除普通跑只保留 strict,避免同套测试跑两遍。"""
    assert "Run fast unit tests (PR gate)" not in _step_names("tests_fast")
    assert "Run integration tests" not in _step_names("tests_targeted_integration")

    fast_runs = " ".join(step["run"] for step in _job(_load_yaml(CI_WORKFLOW), "tests_fast")["steps"] if "run" in step)
    integration_runs = " ".join(step["run"] for step in _job(_load_yaml(CI_WORKFLOW), "tests_targeted_integration")["steps"] if "run" in step)
    assert "pr-gate-unit-fast --stage unit\n" not in fast_runs
    assert "--stage unit " not in fast_runs and not fast_runs.rstrip().endswith("--stage unit")
    assert "pr-gate-targeted-integration --stage integration\n" not in integration_runs
    assert not any(line.strip().endswith("--stage integration") for line in integration_runs.splitlines())


def test_pr_gate_contract_step_uses_manifest_without_retired_docs_contracts() -> None:
    manifest = importlib.import_module("tools.guardrail_manifest")
    run_script = _step_run("tests_fast", "Run contract guardrail tests (PR gate)")

    assert "python -m tools.guardrail_targets pr-gate-contract" in run_script
    assert "tests/contract/test_no_broad_exception_outside_boundaries.py" in manifest.CONTRACT_GUARDRAIL_TESTS
    assert "tests/contract/test_guardrail_truth_source_rollout_contract.py" not in manifest.iter_pr_gate_contract_targets()


def test_pre_commit_runs_log_policy_and_pre_push_pr_lint_gate() -> None:
    hooks = _local_repo_hooks()

    log_hook = hooks["check-human-readable-logs"]
    assert log_hook["entry"] == "env PYTHONPATH=. .venv/bin/python -m tools.check_human_readable_logs"
    assert log_hook["pass_filenames"] is False

    pre_push_hook = hooks["pr-gate-lint-before-push"]
    assert pre_push_hook["entry"] == "npm run pr:gate:lint"
    assert pre_push_hook["pass_filenames"] is False
    assert pre_push_hook["stages"] == ["pre-push"]


def test_package_pr_gate_scripts_prepare_shared_worktree_venv_before_repo_local_python() -> None:
    package = yaml.safe_load((PROJECT_ROOT / "package.json").read_text(encoding="utf-8"))["scripts"]

    for key in (
        "clean",
        "test",
        "lint",
        "pr:gate:lint",
        "pr:gate:unit-fast",
        "pr:gate:contract",
        "pr:gate:integration",
        "pr:gate",
    ):
        assert package[key].startswith("bash scripts/ensure_worktree_venv.sh && "), (key, package[key])


def test_package_does_not_keep_diluted_pre_push_lint_gate() -> None:
    package = yaml.safe_load((PROJECT_ROOT / "package.json").read_text(encoding="utf-8"))

    assert "pr:gate:pre-push" not in package["scripts"]


def test_static_ban_patterns_gate_runs_human_readable_logs_checker() -> None:
    script = (PROJECT_ROOT / "scripts" / "ci_ban_patterns.sh").read_text(encoding="utf-8")

    assert "python -m tools.check_human_readable_logs" in script


def test_human_readable_logs_checker_is_guardrail_truth_source() -> None:
    surfaces = importlib.import_module("tools.guardrail_manifest").GUARDRAIL_TRUTH_SOURCE_SURFACES

    assert "scripts/ci_ban_patterns.sh" in surfaces["guardrail_script_surface"]
    assert "tools/check_human_readable_logs.py" in surfaces["guardrail_script_surface"]


def test_ci_detect_step_uses_guardrail_targets_classify_changes_cli() -> None:
    result, outputs = _run_detect_step_for_changed_files(
        {
            ".github/workflows/ci.yml": ("name: old\n", "name: new\n"),
        }
    )

    assert result.returncode == 0, result.stderr or result.stdout
    assert outputs["workflow_surface"] == "true"
    assert outputs["guardrail_truth_sources"] == "true"
    detect_script = _extract_changes_job_detect_script(CI_WORKFLOW.read_text(encoding="utf-8"))
    assert "python -m tools.guardrail_targets classify-changes" in detect_script
    assert '--write-github-output "$GITHUB_OUTPUT"' in detect_script
    assert "_legacy_detect_changes_for_shadow_compare" not in detect_script
    assert "guardrail-classify-shadow=" not in detect_script


def test_ci_detect_step_finishes_single_truth_source_cutover() -> None:
    result, outputs = _run_detect_step_for_changed_files(
        {
            "README.md": (
                "old\n",
                "new\n",
            ),
        }
    )

    assert result.returncode == 0, result.stderr or result.stdout
    assert outputs["docs_only"] == "true"
    assert outputs["active_guardrail_docs_surface"] == "false"
    assert outputs["guardrail_truth_sources"] == "false"
    workflow_text = CI_WORKFLOW.read_text(encoding="utf-8")
    assert "_legacy_detect_changes_for_shadow_compare" not in workflow_text
    assert "guardrail-classify-shadow=" not in workflow_text
    assert "shadow_match" not in workflow_text


def test_ci_detect_step_does_not_hand_write_formal_outputs_in_shell() -> None:
    workflow_text = CI_WORKFLOW.read_text(encoding="utf-8")
    detect_script = _extract_changes_job_detect_script(workflow_text)

    assert '--write-github-output "$GITHUB_OUTPUT"' in detect_script
    assert 'echo "workflow_surface=' not in detect_script
    assert 'echo "guardrail_truth_sources=' not in detect_script
