from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import tools.guardrail_targets as guardrail_targets

ROOT = Path(__file__).resolve().parents[3]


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


def test_classification_surface_precedence_is_ordered_and_explicit() -> None:
    assert guardrail_targets.CLASSIFICATION_SURFACE_PRECEDENCE == (
        "workflow_surface",
        "pre_commit_surface",
        "guardrail_script_surface",
        "baseline_surface",
        "contract_surface",
        "active_guardrail_docs_surface",
    )


def test_classify_changes_promotes_active_docs_only_when_marker_changes() -> None:
    result = guardrail_targets.classify_changes(
        ["docs/GOVERNANCE_LEDGER.md"],
        read_patch=lambda _path: "+## 当前工程门禁分类词表与累积验证\n",
    )
    assert result["docs_only"] is False
    assert result["active_guardrail_docs_surface"] is True
    assert result["guardrail_truth_sources"] is True


def test_classify_changes_keeps_plain_docs_change_outside_truth_source_surface() -> None:
    result = guardrail_targets.classify_changes(
        ["docs/GOVERNANCE_LEDGER.md"],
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

    assert guardrail_targets.main(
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
    ) == 0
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
