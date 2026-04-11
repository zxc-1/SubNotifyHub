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
CI_FULL_WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "ci-full.yml"
CI_DOC = PROJECT_ROOT / "docs" / "CI_LAYERED_STRATEGY.md"
GOVERNANCE_LEDGER = PROJECT_ROOT / "docs" / "GOVERNANCE_LEDGER.md"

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
CI_CLASSIFICATION_SECTION_HEADING = "### 当前分类词表与累积验证规则"
CI_GUARDRAIL_VOCAB_LINE = (
    "- 当前工程门禁统一使用 `docs-only`、`guardrail-truth-source-only`、"
    "`baseline-only`、`workflow-only`、`pre-commit-only`、`tests-only` 这套词表。"
)
CI_ACCUMULATED_VALIDATION_LINE = (
    '- 现行裁决不是先挑一个主标签拍板，而是按“触碰到的 truth-source surface '
    '累积最低必跑验证”收口。'
)
CI_SURFACE_DETECT_LINE = (
    "- changed-file detect 会显式识别 `.github/workflows/*`、"
    "`.pre-commit-config.yaml`、`tools/check_layering.py`、"
    "`tools/check_modularity.py`、`tools/scan_swallowed_exceptions.py`、"
    "`tools/baselines/*`、`tests/contract/*` 和受控 active docs surface，并统一汇总到 "
    "`guardrail_truth_sources`。"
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
GOVERNANCE_CLASSIFICATION_SECTION_HEADING = "## 当前工程门禁分类词表与累积验证"
GOVERNANCE_GUARDRAIL_VOCAB_LINE = (
    "- 当前工程门禁统一使用 `docs-only`、`guardrail-truth-source-only`、"
    "`baseline-only`、`workflow-only`、`pre-commit-only`、`tests-only` 这套词表，不再另起主标签名。"
)
GOVERNANCE_ACCUMULATED_VALIDATION_LINE = (
    '- 现行裁决不是主标签裁决，而是按“触碰到的 truth-source surface '
    '累积最低必跑验证”收口：命中 workflow / pre-commit / guardrail scripts / '
    "baselines / contract / active docs 哪一面，就累积那一面的最低验证。"
)
GOVERNANCE_FAST_GUARDRAIL_CHAIN_LINE = (
    "- 现行 PR gate 的 fast guardrail 链只要命中 `python_code`、`ci_files` 或 "
    "`guardrail_truth_sources` 就必须保持可达；`baseline-only`、`workflow-only`、"
    "`pre-commit-only` 与受控 active docs 同步面都不能再按普通 docs-only 放过。"
)
GOVERNANCE_LEGACY_PYTHON_OR_CI_FILES_RULE_LINE = (
    "- 上述 broad-exception contract 虽已进入现行 PR gate contract step，"
    "但该 step 只在 `python_code || ci_files` 命中时运行；`docs-only` 与 "
    "`baseline-only` 变更不能默认享受这道自动锁门。"
)
MAIN_FULL_SUITE_ROUTING_LINE = (
    "- `tests-only` 场景会按 suite 粒度路由：只改 `tests/unit/*` 跑 unit，"
    "只改 `tests/integration/*` 跑 integration，只改 `tests/contract/*` 跑 contract，"
    "只改 `tests/property/*` 跑 property。"
)
MAIN_FULL_NOT_A_MERGE_GATE_LINE = (
    "- Main Full 只是 merge 后的广覆盖回归，不是第二套 merge gate；PR 是否可合并仍以 "
    "`CI / PR Gate` 为准。"
)

REQUIRED_GUARDRAIL_VOCABULARY = [
    "guardrail-truth-source-only",
    "baseline-only",
    "workflow-only",
    "pre-commit-only",
    "触碰到的 truth-source surface 累积最低必跑验证",
]

REQUIRED_GUARDRAIL_SURFACE_OUTPUTS = [
    "workflow_surface",
    "pre_commit_surface",
    "guardrail_script_surface",
    "baseline_surface",
    "contract_surface",
    "active_guardrail_docs_surface",
]

REQUIRED_GUARDRAIL_SURFACE_PATTERNS = [
    ".github/workflows/*",
    ".pre-commit-config.yaml",
    "tools/check_layering.py",
    "tools/check_modularity.py",
    "tools/scan_swallowed_exceptions.py",
    "tools/baselines/*",
    "tests/contract/*",
]

ACTIVE_DOC_SECTION_MATRIX = {
    "docs/CI_LAYERED_STRATEGY.md": [
        "### 1) PR Gate：`.github/workflows/ci.yml`",
        CI_CLASSIFICATION_SECTION_HEADING,
        "## 本地提交护栏",
        "## 本地热点治理",
        "### 2) Main Full：`.github/workflows/ci-full.yml`",
        "### 3) Nightly Regression：`.github/workflows/ci-nightly.yml`",
    ],
    "docs/GOVERNANCE_LEDGER.md": [
        GOVERNANCE_CLASSIFICATION_SECTION_HEADING,
        "## strict hotspot bundle",
    ],
}

CONTROLLED_DOC_FALLBACK_MARKERS = {
    "docs/CI_LAYERED_STRATEGY.md": [
        "### Layering truth source",
        CI_BASELINE_TRUTH_SOURCE_LINE,
        CI_CONTRACT_GUARDRAIL_LINE,
        CI_GUARDRAIL_VOCAB_LINE,
        CI_ACCUMULATED_VALIDATION_LINE,
        CI_SURFACE_DETECT_LINE,
        "`check_layering.py is the only active merge gate.`",
        "`check_layering_imports.py stays offline until its rules match the live gate.`",
    ],
    "docs/GOVERNANCE_LEDGER.md": [
        "- 但“当前已生效门禁”仍以本台账和仓库现行 CI / pre-commit / contract 配置为准，不能把 rollout 目标态当成现状。",
        GOVERNANCE_ACTIVE_MERGE_GATE_LINE,
        GOVERNANCE_MACHINE_TRUTH_SOURCE_LINE,
        GOVERNANCE_BASELINE_TRUTH_SOURCE_LINE,
        GOVERNANCE_CONTRACT_STEP_LINE,
        GOVERNANCE_GUARDRAIL_VOCAB_LINE,
        GOVERNANCE_ACCUMULATED_VALIDATION_LINE,
        GOVERNANCE_FAST_GUARDRAIL_CHAIN_LINE,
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
        CI_BACKGROUND_TEXT + CI_CLASSIFICATION_SECTION_HEADING + "\n",
        id="ci-strategy-classification-heading-upgrades",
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
        GOVERNANCE_BACKGROUND_TEXT + GOVERNANCE_CLASSIFICATION_SECTION_HEADING + "\n",
        id="governance-ledger-classification-heading-upgrades",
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
        GOVERNANCE_BACKGROUND_TEXT + GOVERNANCE_GUARDRAIL_VOCAB_LINE + "\n",
        id="governance-ledger-vocabulary-line-upgrades",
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
        GOVERNANCE_BACKGROUND_TEXT + GOVERNANCE_ACCUMULATED_VALIDATION_LINE + "\n",
        id="governance-ledger-accumulated-validation-line-upgrades",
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


def _ci_full_detect_run_script() -> str:
    return _detect_step(_load_yaml(CI_FULL_WORKFLOW))["run"]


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


def _render_ci_full_detect_script(before_sha: str, head_sha: str) -> str:
    run_script = _ci_full_detect_run_script()
    return (
        MAPFILE_COMPAT_SHIM
        + "\n"
        + run_script.replace("${{ github.event.before }}", before_sha).replace(
            "${{ github.sha }}",
            head_sha,
        )
    )


def _run_detect_step_for_changed_files(
    file_changes: dict[str, tuple[str, str]],
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    with TemporaryDirectory() as tmpdir:
        repo = Path(tmpdir)
        output_file = repo / "github_output.txt"

        _git(repo, "init")
        _git(repo, "config", "user.name", "Contract Bot")
        _git(repo, "config", "user.email", "contract-bot@example.com")

        for relative_path, (base_text, _) in file_changes.items():
            target = repo / relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(base_text, encoding="utf-8")

        _git(repo, "add", "--all")
        _git(repo, "commit", "-m", "base")
        base_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

        for relative_path, (_, head_text) in file_changes.items():
            target = repo / relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(head_text, encoding="utf-8")

        _git(repo, "add", "--all")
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


def _run_detect_step_for_doc_patch(
    doc_path: str,
    base_text: str,
    head_text: str,
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    return _run_detect_step_for_changed_files({doc_path: (base_text, head_text)})


def _run_ci_full_detect_step_for_changed_files(
    file_changes: dict[str, tuple[str, str]],
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    with TemporaryDirectory() as tmpdir:
        repo = Path(tmpdir)
        output_file = repo / "github_output.txt"

        _git(repo, "init")
        _git(repo, "config", "user.name", "Contract Bot")
        _git(repo, "config", "user.email", "contract-bot@example.com")

        for relative_path, (base_text, _) in file_changes.items():
            target = repo / relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(base_text, encoding="utf-8")

        _git(repo, "add", "--all")
        _git(repo, "commit", "-m", "base")
        before_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

        for relative_path, (_, head_text) in file_changes.items():
            target = repo / relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(head_text, encoding="utf-8")

        _git(repo, "add", "--all")
        _git(repo, "commit", "-m", "head")
        head_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

        output_file.write_text("", encoding="utf-8")
        env = os.environ.copy()
        env.update(
            {
                "GITHUB_EVENT_NAME": "push",
                "GITHUB_OUTPUT": str(output_file),
            }
        )
        result = subprocess.run(
            ["bash", "-c", _render_ci_full_detect_script(before_sha, head_sha)],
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


CI_FULL_TESTS_ONLY_ROUTING_CASES = [
    pytest.param(
        {"tests/unit/test_main_full_unit_only.py": ("def test_old():\n    assert True\n", "def test_new():\n    assert True\n")},
        {
            "docs_only": "false",
            "ci_only": "false",
            "tests_only": "true",
            "run_lint": "true",
            "run_unit": "true",
            "run_integration": "false",
            "run_contract": "false",
            "run_property": "false",
        },
        id="unit-suite-only",
    ),
    pytest.param(
        {
            "tests/test_main_full_root_level.py": (
                "def test_old():\n    assert True\n",
                "def test_new():\n    assert True\n",
            )
        },
        {
            "docs_only": "false",
            "ci_only": "false",
            "tests_only": "true",
            "run_lint": "true",
            "run_unit": "true",
            "run_integration": "false",
            "run_contract": "false",
            "run_property": "false",
        },
        id="root-level-tests-default-to-unit",
    ),
    pytest.param(
        {
            "tests/integration/test_main_full_integration_only.py": (
                "def test_old():\n    assert True\n",
                "def test_new():\n    assert True\n",
            )
        },
        {
            "docs_only": "false",
            "ci_only": "false",
            "tests_only": "true",
            "run_lint": "true",
            "run_unit": "false",
            "run_integration": "true",
            "run_contract": "false",
            "run_property": "false",
        },
        id="integration-suite-only",
    ),
    pytest.param(
        {
            "tests/contract/test_main_full_contract_only.py": (
                "def test_old():\n    assert True\n",
                "def test_new():\n    assert True\n",
            )
        },
        {
            "docs_only": "false",
            "ci_only": "false",
            "tests_only": "true",
            "run_lint": "true",
            "run_unit": "false",
            "run_integration": "false",
            "run_contract": "true",
            "run_property": "false",
        },
        id="contract-suite-only",
    ),
    pytest.param(
        {
            "tests/property/test_main_full_property_only.py": (
                "def test_old():\n    assert True\n",
                "def test_new():\n    assert True\n",
            )
        },
        {
            "docs_only": "false",
            "ci_only": "false",
            "tests_only": "true",
            "run_lint": "true",
            "run_unit": "false",
            "run_integration": "false",
            "run_contract": "false",
            "run_property": "true",
        },
        id="property-suite-only",
    ),
]


GUARDRAIL_SURFACE_EXECUTION_CASES = [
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
    pytest.param(
        {
            "docs/CI_LAYERED_STRATEGY.md": (
                CI_BACKGROUND_TEXT,
                CI_BACKGROUND_TEXT + CI_CLASSIFICATION_SECTION_HEADING + "\n",
            )
        },
        {
            "docs_only": "false",
            "guardrail_truth_sources": "true",
            "active_guardrail_docs_surface": "true",
        },
        id="active-docs-surface",
    ),
    pytest.param(
        {
            "docs/GOVERNANCE_LEDGER.md": (
                GOVERNANCE_BACKGROUND_TEXT,
                GOVERNANCE_BACKGROUND_TEXT + GOVERNANCE_CLASSIFICATION_SECTION_HEADING + "\n",
            )
        },
        {
            "docs_only": "false",
            "guardrail_truth_sources": "true",
            "active_guardrail_docs_surface": "true",
        },
        id="governance-ledger-active-docs-surface",
    ),
]


def test_pr_gate_does_not_skip_active_guardrail_docs_at_trigger_level() -> None:
    workflow = _load_yaml(CI_WORKFLOW)
    pull_request = _workflow_on(workflow)["pull_request"]
    assert "paths-ignore" not in pull_request


def test_engineering_docs_publish_the_current_guardrail_vocabulary() -> None:
    for doc_path in (CI_DOC, GOVERNANCE_LEDGER):
        content = _read(doc_path)
        missing = [term for term in REQUIRED_GUARDRAIL_VOCABULARY if term not in content]
        assert not missing, (doc_path.name, missing)


def test_engineering_docs_publish_accumulated_truth_source_surface_rule() -> None:
    for doc_path in (CI_DOC, GOVERNANCE_LEDGER):
        content = _read(doc_path)
        assert "触碰到的 truth-source surface 累积最低必跑验证" in content, doc_path.name
        assert (
            "不是主标签裁决" in content or "不是先挑一个主标签拍板" in content
        ), doc_path.name


def test_ci_strategy_publishes_main_full_suite_routing_contract() -> None:
    content = _read(CI_DOC)
    assert MAIN_FULL_NOT_A_MERGE_GATE_LINE in content
    assert MAIN_FULL_SUITE_ROUTING_LINE in content


def test_governance_ledger_does_not_publish_legacy_python_or_ci_files_rule() -> None:
    content = _read(GOVERNANCE_LEDGER)
    assert GOVERNANCE_LEGACY_PYTHON_OR_CI_FILES_RULE_LINE not in content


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


@pytest.mark.parametrize(("file_changes", "expected_outputs"), CI_FULL_TESTS_ONLY_ROUTING_CASES)
def test_ci_full_routes_tests_only_changes_to_the_correct_suite(
    file_changes: dict[str, tuple[str, str]],
    expected_outputs: dict[str, str],
) -> None:
    result, outputs = _run_ci_full_detect_step_for_changed_files(file_changes)

    assert result.returncode == 0, result.stderr or result.stdout

    for key, expected in expected_outputs.items():
        assert outputs[key] == expected, (key, expected, outputs)
