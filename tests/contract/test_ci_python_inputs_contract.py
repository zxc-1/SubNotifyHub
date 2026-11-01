from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from tools import guardrail_targets

ROOT = Path(__file__).resolve().parents[2]


def _selected_pr_jobs(paths: list[str], tmp_path: Path) -> set[str]:
    output_file = tmp_path / "github-output"
    arguments = ["classify-changes", "--event-name", "pull_request", "--write-github-output", str(output_file)]
    for path in paths:
        arguments.extend(["--changed-path", path])
    assert guardrail_targets.main(arguments) == 0
    step_outputs = dict(line.split("=", 1) for line in output_file.read_text(encoding="utf-8").splitlines())
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    job_outputs = {}
    for name, expression in jobs["changes"]["outputs"].items():
        match = re.fullmatch(r"\$\{\{ steps\.detect\.outputs\.(\w+) \}\}", expression)
        assert match is not None, expression
        job_outputs[name] = step_outputs[match[1]]

    selected = set()
    for name in ("tests_fast", "tests_targeted_integration"):
        expression = (
            re.sub(
                r"needs\.changes\.outputs\.(\w+)",
                lambda match: repr(job_outputs.get(match[1], "")),
                jobs[name]["if"],
            )
            .replace("&&", " and ")
            .replace("||", " or ")
        )
        if eval(expression, {"__builtins__": {}}, {}):
            selected.add(name)
    return selected


@pytest.mark.parametrize(
    "path",
    [
        "requirements/requirements.txt",
        "requirements/requirements.lock",
        "requirements/requirements-dev.txt",
        "requirements/requirements-dev.lock",
        "pyproject.toml",
        "pytest.ini",
        "Dockerfile",
        "docker-compose.yaml",
        "docker-entrypoint.sh",
        ".github/actions/setup-python-deps/action.yml",
        "notifier/worker.py",
    ],
)
def test_python_inputs_reach_existing_pr_unit_contract_and_integration_jobs(path: str, tmp_path: Path) -> None:
    assert _selected_pr_jobs([path], tmp_path) == {"tests_fast", "tests_targeted_integration"}


@pytest.mark.parametrize("paths", [["README.md"], ["docs/guide.md"], ["README.md", "docs/guide.md"]])
def test_documentation_changes_do_not_select_python_test_jobs(paths: list[str], tmp_path: Path) -> None:
    assert _selected_pr_jobs(paths, tmp_path) == set()


def test_baseline_only_changes_keep_fast_contract_gate(tmp_path: Path) -> None:
    assert _selected_pr_jobs(["tools/baselines/broad_exception_paths.txt"], tmp_path) == {"tests_fast"}


def test_mixed_docs_and_dependency_changes_still_select_both_jobs(tmp_path: Path) -> None:
    assert _selected_pr_jobs(["README.md", "requirements/requirements.lock"], tmp_path) == {"tests_fast", "tests_targeted_integration"}


def test_empty_diff_conservatively_selects_both_jobs(tmp_path: Path) -> None:
    assert _selected_pr_jobs([], tmp_path) == {"tests_fast", "tests_targeted_integration"}
