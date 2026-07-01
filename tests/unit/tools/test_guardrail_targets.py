from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

import tools.guardrail_targets as guardrail_targets

ROOT = Path(__file__).resolve().parents[3]


def _guardrail_manifest_module():
    return importlib.import_module("tools.guardrail_manifest")


def test_run_pre_commit_modularity_skips_non_hotspot_paths(monkeypatch) -> None:
    monkeypatch.setattr(
        guardrail_targets,
        "run_strict_modularity",
        lambda: (_ for _ in ()).throw(AssertionError("strict modularity should not run")),
    )

    assert guardrail_targets.run_pre_commit_modularity(["tests/unit/test_guardrail_targets.py"]) == 0


def test_run_pre_commit_modularity_runs_for_hotspot_paths(monkeypatch) -> None:
    calls: list[str] = []

    def fake_run_strict_modularity() -> int:
        calls.append("strict")
        return 7

    monkeypatch.setattr(guardrail_targets, "run_strict_modularity", fake_run_strict_modularity)

    assert guardrail_targets.run_pre_commit_modularity(["services/crawler/usecases.py"]) == 7
    assert calls == ["strict"]


def test_run_pre_commit_modularity_runs_for_empty_path_list(monkeypatch) -> None:
    calls: list[str] = []

    def fake_run_strict_modularity() -> int:
        calls.append("strict")
        return 5

    monkeypatch.setattr(guardrail_targets, "run_strict_modularity", fake_run_strict_modularity)

    assert guardrail_targets.run_pre_commit_modularity([]) == 5
    assert calls == ["strict"]


def test_guardrail_targets_main_dispatches_check_modularity(monkeypatch) -> None:
    calls: list[str] = []

    def fake_run_strict_modularity() -> int:
        calls.append("strict")
        return 3

    monkeypatch.setattr(guardrail_targets, "run_strict_modularity", fake_run_strict_modularity)

    assert guardrail_targets.main(["check-modularity"]) == 3
    assert calls == ["strict"]


def test_guardrail_targets_main_dispatches_pre_commit_check_modularity(monkeypatch) -> None:
    seen: list[list[str]] = []

    def fake_run_pre_commit_modularity(paths: list[str]) -> int:
        seen.append(paths)
        return 4

    monkeypatch.setattr(guardrail_targets, "run_pre_commit_modularity", fake_run_pre_commit_modularity)

    assert guardrail_targets.main(["pre-commit-check-modularity", "notifier/worker.py", "tests/unit/test_guardrail_targets.py"]) == 4
    assert seen == [["notifier/worker.py", "tests/unit/test_guardrail_targets.py"]]


def test_guardrail_targets_main_dispatches_pr_gate_lint(monkeypatch) -> None:
    seen: list[str] = []

    def fake_run_pr_gate_lint(*, stage: str = "all") -> int:
        seen.append(stage)
        return 6

    monkeypatch.setattr(guardrail_targets, "run_pr_gate_lint", fake_run_pr_gate_lint)

    assert guardrail_targets.main(["pr-gate-lint", "--stage", "typecheck"]) == 6
    assert seen == ["typecheck"]


def test_pr_gate_lint_includes_local_only_path_guard(monkeypatch) -> None:
    calls: list[str] = []

    def fake_stage(name: str):
        def _run() -> int:
            calls.append(name)
            return 0

        return _run

    monkeypatch.setattr(guardrail_targets, "_run_ruff_stage", fake_stage("ruff"))
    monkeypatch.setattr(guardrail_targets, "_run_compile_stage", fake_stage("compile"))
    monkeypatch.setattr(guardrail_targets, "_run_ban_patterns_stage", fake_stage("ban-patterns"))
    monkeypatch.setattr(guardrail_targets, "_run_local_only_paths_stage", fake_stage("local-only-paths"))
    monkeypatch.setattr(guardrail_targets, "_run_layering_stage", fake_stage("layering"))
    monkeypatch.setattr(guardrail_targets, "_run_modularity_stage", fake_stage("modularity"))
    monkeypatch.setattr(guardrail_targets, "_run_modularity_strict_hotspots_stage", fake_stage("modularity-strict-hotspots"))
    monkeypatch.setattr(guardrail_targets, "_run_swallowed_exceptions_stage", fake_stage("swallowed-exceptions"))
    monkeypatch.setattr(guardrail_targets, "_run_typecheck_stage", fake_stage("typecheck"))

    assert guardrail_targets.run_pr_gate_lint(stage="all") == 0
    assert "local-only-paths" in calls


def test_compile_stage_compiles_tracked_python_files_only(monkeypatch) -> None:
    commands: list[list[str]] = []

    monkeypatch.setattr(
        guardrail_targets,
        "_tracked_python_files",
        lambda: ["admin/routes.py", "tools/guardrail_targets.py"],
        raising=False,
    )

    def fake_run_command(command, *, env=None):  # type: ignore[no-untyped-def]
        commands.append(list(command))
        assert env is not None
        assert env["PYTHONPYCACHEPREFIX"]
        return 0

    monkeypatch.setattr(guardrail_targets, "_run_command", fake_run_command)

    assert guardrail_targets._run_compile_stage() == 0
    assert commands == [
        [
            sys.executable,
            "-m",
            "py_compile",
            "admin/routes.py",
            "tools/guardrail_targets.py",
        ]
    ]


def test_tracked_python_files_skips_deleted_worktree_paths(tmp_path, monkeypatch) -> None:
    existing = tmp_path / "admin" / "routes.py"
    deleted = tmp_path / "tests" / "unit" / "deleted_test.py"
    existing.parent.mkdir(parents=True)
    existing.write_text("pass\n", encoding="utf-8")

    def fake_run(command, *, check=False, stdout=None):  # type: ignore[no-untyped-def]
        assert command == ["git", "ls-files", "-z", "*.py"]
        assert check is False
        assert stdout is subprocess.PIPE
        payload = b"admin/routes.py\0tests/unit/deleted_test.py\0"
        return subprocess.CompletedProcess(command, 0, stdout=payload)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(guardrail_targets.subprocess, "run", fake_run)

    assert guardrail_targets._tracked_python_files() == ["admin/routes.py"]
    assert not deleted.exists()


def test_pr_gate_unit_strict_turns_unhandled_thread_warning_into_error(monkeypatch) -> None:
    commands: list[list[str]] = []

    def fake_run_command(command, *, env=None):  # type: ignore[no-untyped-def]
        commands.append(list(command))
        assert env is not None
        assert env["SAFE_CONTEXT_STRICT"] == "1"
        assert env["CI_LOG_STRICT"] == "1"
        return 0

    monkeypatch.setattr(guardrail_targets, "_run_command", fake_run_command)

    assert guardrail_targets.run_pr_gate_unit_fast(stage="unit-strict") == 0

    assert commands
    assert "-W" in commands[0]
    assert "error::pytest.PytestUnhandledThreadExceptionWarning" in commands[0]


def test_pr_gate_unit_stage_runs_in_parallel_with_xdist(monkeypatch) -> None:
    """unit 套件经 xdist 并行执行（wait-bound，实测 n=8 约 3.3x 提速，零 flaky）。"""
    commands: list[list[str]] = []

    def fake_run_command(command, *, env=None):  # type: ignore[no-untyped-def]
        commands.append(list(command))
        return 0

    monkeypatch.setattr(guardrail_targets, "_run_command", fake_run_command)

    assert guardrail_targets.run_pr_gate_unit_fast(stage="unit") == 0

    assert commands
    cmd = commands[0]
    assert "-n" in cmd, cmd
    assert cmd[cmd.index("-n") + 1] == "auto", cmd


def test_pr_gate_unit_fast_all_runs_only_strict_stage(monkeypatch) -> None:
    calls: list[bool] = []

    def fake_run_unit_stage(*, strict: bool, junit_name: str) -> int:
        calls.append(strict)
        return 0

    monkeypatch.setattr(guardrail_targets, "_run_unit_stage", fake_run_unit_stage)

    assert guardrail_targets.run_pr_gate_unit_fast(stage="all") == 0

    assert calls == [True]


def test_pr_gate_integration_stage_runs_in_parallel_with_xdist(monkeypatch) -> None:
    """integration 套件同样 wait-bound，PR gate runner 应通过 xdist 并行执行。"""
    commands: list[list[str]] = []

    def fake_run_command(command, *, env=None):  # type: ignore[no-untyped-def]
        commands.append(list(command))
        return 0

    monkeypatch.setattr(guardrail_targets, "_run_command", fake_run_command)
    monkeypatch.setattr(guardrail_targets, "_integration_targets_for_pr_gate", lambda: ["tests/integration/demo"])

    assert guardrail_targets.run_pr_gate_targeted_integration(stage="integration") == 0

    assert commands
    cmd = commands[0]
    assert "-n" in cmd, cmd
    assert cmd[cmd.index("-n") + 1] == "auto", cmd


def test_pr_gate_targeted_integration_all_runs_only_strict_stage(monkeypatch) -> None:
    calls: list[bool] = []

    def fake_run_integration_stage(*, strict: bool, junit_name: str) -> int:
        calls.append(strict)
        return 0

    monkeypatch.setattr(guardrail_targets, "_run_integration_stage", fake_run_integration_stage)

    assert guardrail_targets.run_pr_gate_targeted_integration(stage="all") == 0

    assert calls == [True]


def test_guardrail_targets_main_dispatches_pr_gate(monkeypatch) -> None:
    calls: list[str] = []

    def fake_run_pr_gate() -> int:
        calls.append("pr-gate")
        return 8

    monkeypatch.setattr(guardrail_targets, "run_pr_gate", fake_run_pr_gate)

    assert guardrail_targets.main(["pr-gate"]) == 8
    assert calls == ["pr-gate"]


def test_r1_tg_entry_owner_write_set_is_locked_in_guardrail_targets() -> None:
    assert guardrail_targets.R1_TG_ENTRY_OWNER_WRITE_SET == (
        "tg_bot/app/router.py",
        "tg_bot/app/dispatcher.py",
        "tg_bot/app/dispatch_message.py",
        "tg_bot/app/feature_registry.py",
        "tg_bot/app/url_handler_registry.py",
        "tg_bot/common/parser.py",
        "tg_bot/features/share/service.py",
        "tg_bot/features/share/callback_compat.py",
    )


def test_r1_tg_entry_excluded_paths_are_locked_in_guardrail_targets() -> None:
    assert guardrail_targets.R1_TG_ENTRY_EXCLUDED_PATHS == (
        "tg_bot/features/cloud115/__init__.py",
        "tg_bot/features/cloud115/service.py",
        "tg_bot/features/cloud115/offline_file_confirm.py",
        "tg_bot/app/parse_urls.py",
        "tg_bot/common/parser_share.py",
        "tg_bot/features/share/callbacks.py",
    )


def test_classification_surface_precedence_is_ordered_and_explicit() -> None:
    assert guardrail_targets.CLASSIFICATION_SURFACE_PRECEDENCE == _guardrail_manifest_module().CLASSIFICATION_SURFACE_PRECEDENCE


def test_guardrail_targets_reexports_shared_manifest_truth_sources() -> None:
    manifest = _guardrail_manifest_module()
    assert guardrail_targets.STRICT_HOTSPOT_PATHS is manifest.STRICT_HOTSPOT_PATHS
    assert guardrail_targets.CLASSIFICATION_SURFACE_PRECEDENCE is manifest.CLASSIFICATION_SURFACE_PRECEDENCE
    assert guardrail_targets.GUARDRAIL_TRUTH_SOURCE_SURFACES is manifest.GUARDRAIL_TRUTH_SOURCE_SURFACES
    assert guardrail_targets.ACTIVE_GUARDRAIL_DOC_MARKERS is manifest.ACTIVE_GUARDRAIL_DOC_MARKERS


def test_manifest_contract_bundle_stays_out_of_guardrail_targets_module() -> None:
    source = Path(guardrail_targets.__file__).read_text(encoding="utf-8")
    assert "CONTRACT_GUARDRAIL_TESTS" not in source
    assert "test_governance_guardrails_contract.py" not in source
    assert _guardrail_manifest_module().CONTRACT_GUARDRAIL_TESTS


def test_classify_changes_keeps_readme_only_even_when_old_marker_changes() -> None:
    result = guardrail_targets.classify_changes(
        ["README.md"],
        read_patch=lambda _path: "+## 当前工程门禁分类词表与累积验证\n",
    )
    assert result["docs_only"] is True
    assert result["active_guardrail_docs_surface"] is False
    assert result["guardrail_truth_sources"] is False


def test_classify_changes_keeps_plain_readme_change_outside_truth_source_surface() -> None:
    result = guardrail_targets.classify_changes(
        ["README.md"],
        read_patch=lambda _path: "+这是一段普通补充说明\n",
    )
    assert result["docs_only"] is True
    assert result["active_guardrail_docs_surface"] is False
    assert result["guardrail_truth_sources"] is False


def test_classify_changes_marks_machine_surfaces_and_reasons() -> None:
    result = guardrail_targets.classify_changes(
        [
            ".github/workflows/ci.yml",
            ".pre-commit-config.yaml",
            "tools/check_modularity.py",
            "tools/baselines/broad_exception_paths.txt",
            "tests/contract/test_governance_guardrails_contract.py",
        ],
        read_patch=lambda _path: "",
    )

    assert result["docs_only"] is False
    assert result["workflow_surface"] is True
    assert result["pre_commit_surface"] is True
    assert result["guardrail_script_surface"] is True
    assert result["baseline_surface"] is True
    assert result["contract_surface"] is True
    assert result["guardrail_truth_sources"] is True
    assert result["reasons"]["workflow_surface"] == [".github/workflows/ci.yml"]
    assert result["reasons"]["pre_commit_surface"] == [".pre-commit-config.yaml"]


def test_guardrail_targets_main_dispatches_classify_changes_json(monkeypatch) -> None:
    calls: list[tuple[list[str], bool]] = []

    def fake_classify_changes(paths: list[str], *, read_patch):  # type: ignore[no-untyped-def]
        calls.append((paths, callable(read_patch)))
        return {
            "docs_only": False,
            "python_code": False,
            "ci_files": False,
            "guardrail_truth_sources": True,
            "workflow_surface": True,
            "pre_commit_surface": False,
            "guardrail_script_surface": False,
            "baseline_surface": False,
            "contract_surface": False,
            "active_guardrail_docs_surface": False,
            "reasons": {"workflow_surface": [".github/workflows/ci.yml"]},
        }

    monkeypatch.setattr(guardrail_targets, "classify_changes", fake_classify_changes)

    assert (
        guardrail_targets.main(
            [
                "classify-changes",
                "--event-name",
                "pull_request",
                "--changed-path",
                ".github/workflows/ci.yml",
                "--format",
                "json",
                "--include-reasons",
            ]
        )
        == 0
    )
    assert calls == [([".github/workflows/ci.yml"], True)]


def test_guardrail_targets_cli_supports_merge_group_short_circuit() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.guardrail_targets",
            "classify-changes",
            "--event-name",
            "merge_group",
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
    assert payload["flags"]["docs_only"] is False
    assert payload["flags"]["python_code"] is True
    assert payload["flags"]["ci_files"] is True
    assert payload["flags"]["guardrail_truth_sources"] is True
    assert payload["reasons"]["event_name"] == ["merge_group"]
