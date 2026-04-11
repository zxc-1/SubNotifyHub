from __future__ import annotations

import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"

CI_BACKGROUND_TEXT = "普通说明：这里先放一段背景。\n"
GOVERNANCE_BACKGROUND_TEXT = "历史台账：这里先放一段背景。\n"

CI_BASELINE_TRUTH_SOURCE_LINE = (
    "- changed-file detect 会把 `tools/baselines/broad_exception_paths.txt` 标成 "
    "`guardrail_truth_sources`，因此 broad-exception baseline-only 变更也会命中 "
    "`tests / unit-fast` 的 contract guardrail step；纯 docs-only PR 仍按现有策略跳过。"
    "若本地 Git 基线异常或命中条件不确定，必须做显式验证。"
)
CI_CONTRACT_GUARDRAIL_LINE = (
    "- `Run contract guardrail tests (PR gate)` 需要显式覆盖 "
    "`tests/contract/test_governance_guardrails_contract.py`、"
    "`tests/contract/test_hotspot_guardrails_phase2_contract.py`、"
    "`tests/contract/test_no_broad_exception_outside_boundaries.py`，"
    "把治理护栏同步和 broad-exception baseline 一起锁进现行 PR gate。"
)
GOVERNANCE_ACTIVE_MERGE_GATE_LINE = (
    "- 当前 active merge gate 仍是 strict hotspot bundle、复杂度门禁、分层门禁、"
    "静默吞异常门、broad-exception contract 和热点同步 contract。"
)
GOVERNANCE_MACHINE_TRUTH_SOURCE_LINE = (
    "- `tests/contract/test_no_broad_exception_outside_boundaries.py` 与 "
    "`tools/baselines/broad_exception_paths.txt` 仍是 broad-exception 的机器真相源，"
    "且该 contract 已进入 PR gate。"
)
GOVERNANCE_BASELINE_TRUTH_SOURCE_LINE = (
    "- `tools/baselines/broad_exception_paths.txt` 属于 guardrail truth source；"
    "即便 PR 只改这个 baseline 文件，`tests / unit-fast` 里的 contract "
    "guardrail step 也必须照常运行。"
)
GOVERNANCE_CONTRACT_STEP_LINE = (
    "- 现行 PR gate 的 CI contract step 必须显式运行 "
    "`test_governance_guardrails_contract.py`、"
    "`test_hotspot_guardrails_phase2_contract.py`、"
    "`tests/contract/test_no_broad_exception_outside_boundaries.py`。"
)
GOVERNANCE_DOCS_ONLY_LOCK_LINE = (
    "- 上述 broad-exception contract 虽已进入现行 PR gate contract step，"
    "但该 step 只在 `python_code || ci_files` 命中时运行；`docs-only` 与 "
    "`baseline-only` 变更不能默认享受这道自动锁门。"
)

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
        "### Layering truth source",
        CI_BASELINE_TRUTH_SOURCE_LINE,
        CI_CONTRACT_GUARDRAIL_LINE,
        "`check_layering.py is the only active merge gate.`",
        "`check_layering_imports.py stays offline until its rules match the live gate.`",
    ],
    "docs/GOVERNANCE_LEDGER.md": [
        "- 但“当前已生效门禁”仍以本台账和仓库现行 CI / pre-commit / contract 配置为准，不能把 rollout 目标态当成现状。",
        GOVERNANCE_ACTIVE_MERGE_GATE_LINE,
        GOVERNANCE_MACHINE_TRUTH_SOURCE_LINE,
        GOVERNANCE_BASELINE_TRUTH_SOURCE_LINE,
        GOVERNANCE_CONTRACT_STEP_LINE,
        GOVERNANCE_DOCS_ONLY_LOCK_LINE,
    ],
}

GENERIC_FALSE_POSITIVE_CASES = [
    pytest.param(
        "docs/CI_LAYERED_STRATEGY.md",
        CI_BACKGROUND_TEXT,
        CI_BACKGROUND_TEXT + "这里是现行流程的历史说明，只是提到 truth source，不代表受控条款。\n",
        id="ci-strategy-generic-terms-do-not-upgrade",
    ),
    pytest.param(
        "docs/GOVERNANCE_LEDGER.md",
        GOVERNANCE_BACKGROUND_TEXT,
        GOVERNANCE_BACKGROUND_TEXT + "这里补一段当前已生效门禁和 guardrail truth source 的历史背景，不是现行事实条目。\n",
        id="governance-ledger-generic-terms-do-not-upgrade",
    ),
]

CONTROLLED_DOC_PATCH_CASES = [
    pytest.param(
        "docs/CI_LAYERED_STRATEGY.md",
        CI_BACKGROUND_TEXT,
        CI_BACKGROUND_TEXT + "### 1) PR Gate：`.github/workflows/ci.yml`\n",
        id="ci-strategy-controlled-heading-upgrades",
    ),
    pytest.param(
        "docs/CI_LAYERED_STRATEGY.md",
        CI_BACKGROUND_TEXT,
        CI_BACKGROUND_TEXT + CI_BASELINE_TRUTH_SOURCE_LINE + "\n",
        id="ci-strategy-live-truth-source-line-upgrades",
    ),
    pytest.param(
        "docs/CI_LAYERED_STRATEGY.md",
        CI_BACKGROUND_TEXT,
        CI_BACKGROUND_TEXT + CI_CONTRACT_GUARDRAIL_LINE + "\n",
        id="ci-strategy-contract-step-line-upgrades",
    ),
    pytest.param(
        "docs/CI_LAYERED_STRATEGY.md",
        CI_BACKGROUND_TEXT,
        CI_BACKGROUND_TEXT + "`check_layering.py is the only active merge gate.`\n",
        id="ci-strategy-controlled-fallback-upgrades",
    ),
    pytest.param(
        "docs/GOVERNANCE_LEDGER.md",
        GOVERNANCE_BACKGROUND_TEXT,
        GOVERNANCE_BACKGROUND_TEXT + "## strict hotspot bundle\n",
        id="governance-ledger-controlled-heading-upgrades",
    ),
    pytest.param(
        "docs/GOVERNANCE_LEDGER.md",
        GOVERNANCE_BACKGROUND_TEXT,
        GOVERNANCE_BACKGROUND_TEXT + GOVERNANCE_ACTIVE_MERGE_GATE_LINE + "\n",
        id="governance-ledger-live-fact-line-upgrades",
    ),
    pytest.param(
        "docs/GOVERNANCE_LEDGER.md",
        GOVERNANCE_BACKGROUND_TEXT,
        GOVERNANCE_BACKGROUND_TEXT + GOVERNANCE_MACHINE_TRUTH_SOURCE_LINE + "\n",
        id="governance-ledger-machine-truth-source-line-upgrades",
    ),
    pytest.param(
        "docs/GOVERNANCE_LEDGER.md",
        GOVERNANCE_BACKGROUND_TEXT,
        GOVERNANCE_BACKGROUND_TEXT + GOVERNANCE_BASELINE_TRUTH_SOURCE_LINE + "\n",
        id="governance-ledger-controlled-fallback-upgrades",
    ),
    pytest.param(
        "docs/CI_LAYERED_STRATEGY.md",
        CI_BACKGROUND_TEXT + CI_CONTRACT_GUARDRAIL_LINE + "\n",
        CI_BACKGROUND_TEXT,
        id="ci-strategy-delete-controlled-line-upgrades",
    ),
    pytest.param(
        "docs/GOVERNANCE_LEDGER.md",
        GOVERNANCE_BACKGROUND_TEXT + GOVERNANCE_MACHINE_TRUTH_SOURCE_LINE + "\n",
        GOVERNANCE_BACKGROUND_TEXT + "这里补一条普通备注，不属于受控条款。\n",
        id="governance-ledger-replace-controlled-line-upgrades",
    ),
]

MAPFILE_COMPAT_SHIM = """
mapfile() {
  if [[ "${1:-}" == "-t" ]]; then
    shift
  fi

  local array_name="$1"
  local line
  eval "$array_name=()"

  while IFS= read -r line; do
    eval "$array_name+=(\\"$line\\")"
  done
}
"""


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _read_active_doc(doc_path: str) -> str:
    return _read(PROJECT_ROOT / doc_path)


def _doc_bound_controlled_markers() -> dict[str, list[str]]:
    doc_paths = dict.fromkeys([*ACTIVE_DOC_SECTION_MATRIX, *CONTROLLED_DOC_FALLBACK_MARKERS])
    return {
        doc_path: [
            *ACTIVE_DOC_SECTION_MATRIX.get(doc_path, []),
            *CONTROLLED_DOC_FALLBACK_MARKERS.get(doc_path, []),
        ]
        for doc_path in doc_paths
    }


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


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )


def _render_detect_script(base_sha: str, head_sha: str) -> str:
    run_script = _detect_run_script()
    return (
        MAPFILE_COMPAT_SHIM
        + "\n"
        + run_script.replace("${{ github.event.pull_request.base.sha }}", base_sha).replace(
            "${{ github.event.pull_request.head.sha }}",
            head_sha,
        )
    )


def _run_detect_step_for_doc_patch(
    doc_path: str,
    base_text: str,
    head_text: str,
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    with TemporaryDirectory() as tmpdir:
        repo = Path(tmpdir)
        target = repo / doc_path
        output_file = repo / "github_output.txt"

        _git(repo, "init")
        _git(repo, "config", "user.name", "Contract Bot")
        _git(repo, "config", "user.email", "contract-bot@example.com")

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(base_text, encoding="utf-8")
        _git(repo, "add", doc_path)
        _git(repo, "commit", "-m", "base")
        base_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

        target.write_text(head_text, encoding="utf-8")
        _git(repo, "add", doc_path)
        _git(repo, "commit", "-m", "head")
        head_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

        output_file.write_text("", encoding="utf-8")
        env = os.environ.copy()
        env.update(
            {
                "GITHUB_EVENT_NAME": "pull_request",
                "GITHUB_OUTPUT": str(output_file),
            }
        )
        result = subprocess.run(
            ["bash", "-c", _render_detect_script(base_sha, head_sha)],
            cwd=repo,
            capture_output=True,
            text=True,
            env=env,
        )

        outputs = {}
        for line in output_file.read_text(encoding="utf-8").splitlines():
            key, value = line.split("=", 1)
            outputs[key] = value

    return result, outputs


def test_pr_gate_does_not_skip_active_guardrail_docs_at_trigger_level() -> None:
    workflow = _load_yaml(CI_WORKFLOW)
    pull_request = _workflow_on(workflow)["pull_request"]
    assert "paths-ignore" not in pull_request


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


def test_pr_gate_contract_step_includes_engineering_rollout_contract() -> None:
    run_script = _named_step(
        _job(_load_yaml(CI_WORKFLOW), "tests_fast"),
        "Run contract guardrail tests (PR gate)",
    )["run"]
    assert "tests/contract/test_engineering_guardrails_rollout_contract.py" in run_script
