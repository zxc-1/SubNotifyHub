from __future__ import annotations

import os
import shlex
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
EXCEPTION_HANDLING = PROJECT_ROOT / "docs" / "EXCEPTION_HANDLING.md"
PRE_COMMIT_CONFIG = PROJECT_ROOT / ".pre-commit-config.yaml"
DEV_VERIFY_SCRIPT = PROJECT_ROOT / "scripts" / "dev_verify.sh"
RUN_GUARDRAILS = PROJECT_ROOT / "tools" / "run_guardrails.py"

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
    "- 当前工程门禁统一使用 `docs-only`、`guardrail-truth-source-only`、`baseline-only`、`workflow-only`、`pre-commit-only`、`tests-only` 这套词表。"
)
CI_ACCUMULATED_VALIDATION_LINE = "- 现行裁决不是先挑一个主标签拍板，而是按“触碰到的 truth-source surface 累积最低必跑验证”收口。"
CI_SURFACE_DETECT_LINE = (
    "- changed-file detect 会显式识别 `.github/workflows/*`、"
    "`.pre-commit-config.yaml`、`tools/check_layering.py`、"
    "`tools/check_modularity.py`、`tools/scan_swallowed_exceptions.py`、"
    "`tools/baselines/*`、`tests/contract/*` 和受控 active docs surface，并统一汇总到 "
    "`guardrail_truth_sources`。"
)
GOVERNANCE_ACTIVE_MERGE_GATE_LINE = (
    "- 当前 active merge gate 仍是 strict hotspot bundle、复杂度门禁、分层门禁、静默吞异常门、broad-exception contract 和热点同步 contract。"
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
    "- 现行裁决不是主标签裁决，而是按“触碰到的 truth-source surface "
    "累积最低必跑验证”收口：命中 workflow / pre-commit / guardrail scripts / "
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
MAIN_FULL_ROOT_LEVEL_TESTS_LINE = "- 根级 `tests/*.py` 默认按 unit 文件直跑；根级 `tests/test_*properties*.py` 按 property 文件直跑。"
MAIN_FULL_TEST_SUPPORT_LINE = (
    "- `tests/conftest.py`、`tests/__init__.py`、`tests/snapshot_utils.py` 这类 helper/support 文件"
    "不会作为 pytest 文件直跑；命中时退回到四套 suite 的更宽回归。"
)
MAIN_FULL_NOT_A_MERGE_GATE_LINE = "- Main Full 只是 merge 后的广覆盖回归，不是第二套 merge gate；PR 是否可合并仍以 `CI / PR Gate` 为准。"

REQUIRED_GUARDRAIL_VOCABULARY = [
    "guardrail-truth-source-only",
    "baseline-only",
    "workflow-only",
    "pre-commit-only",
    "触碰到的 truth-source surface 累积最低必跑验证",
]

REQUIRED_FALLBACK_MARKERS = [
    "Git 基线异常",
    "本地环境异常",
    ".venv/bin",
    "python -m",
    "不允许临时降级到任意系统 Python",
]

CI_PRECOMMIT_BOOTSTRAP_INTRO_LINE = "推荐在本地启用 `pre-commit`，把最容易回归的静态问题挡在提交前："
CI_PRECOMMIT_BOOTSTRAP_COMMANDS = [
    ".venv/bin/python -m pip install pre-commit",
    ".venv/bin/pre-commit install",
    ".venv/bin/pre-commit run --all-files",
]

REPO_LOCAL_HOOK_ENTRY_CONTRACT = {
    "check-layering-baseline": "env PYTHONPATH=. .venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt",
    "check-modularity-staged": "env PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths",
    "scan-swallowed-exceptions-staged": "env PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --brief --paths",
}

CHECK_LAYERING_BASELINE_COMMAND = REPO_LOCAL_HOOK_ENTRY_CONTRACT["check-layering-baseline"].removeprefix("env ")
CHECK_MODULARITY_STAGED_COMMAND = REPO_LOCAL_HOOK_ENTRY_CONTRACT["check-modularity-staged"].removeprefix("env ")
SCAN_SWALLOWED_EXCEPTIONS_STAGED_COMMAND = REPO_LOCAL_HOOK_ENTRY_CONTRACT["scan-swallowed-exceptions-staged"].removeprefix("env ")
SCAN_SWALLOWED_EXCEPTIONS_BASE_COMMAND = SCAN_SWALLOWED_EXCEPTIONS_STAGED_COMMAND.removesuffix(" --brief --paths")

CI_REPO_LOCAL_PRECOMMIT_ENTRY_LINE = (
    "- 本地 pre-commit 示例统一使用 `.venv/bin/pre-commit ...` 这种 repo-local 可执行口径；不要再把裸 `pre-commit ...` 当成现行入口。"
)
CI_LOCAL_ENV_FALLBACK_LINE = (
    "- `.venv/bin/...` 目前只是 repo-local hook 的过渡实现细节；现行约束是命令必须落在仓库"
    "自己的 `.venv` 里。若遇到 `本地环境异常`，先恢复 `.venv` / bootstrap，"
    "不允许临时降级到任意系统 Python。"
)
CI_GIT_BASELINE_PATHS_FALLBACK_LINE = "- 遇到 `Git 基线异常` 时优先显式传 `--paths`，不要继续拿 diff / staged 模式当唯一依据。"
GOVERNANCE_ACTIVE_GATE_FALLBACK_BOUNDARY_LINE = (
    "- 当前 active gate 的异常回退边界只允许回到 repo-local smoke；`workflow-only`、"
    "`pre-commit-only` 仍属于 truth-source surface，不允许重新降成普通 `docs-only`。"
)
GOVERNANCE_SCAN_CHANGED_ONLY_LINE = "- 可以使用 `PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --changed-only --brief`。"
GOVERNANCE_SCAN_EXPLICIT_PATHS_LINE = "- 对静默异常扫描使用 `PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --paths <显式目录>`。"
GOVERNANCE_STRICT_HOTSPOT_COMMAND_LINE = "- 运行 strict hotspot `PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths ...`。"
GOVERNANCE_WORKFLOW_PRECOMMIT_SMOKE_LINE = (
    "- 命中 `workflow-only`、`pre-commit-only`，或出现 `Git 基线异常` / `本地环境异常` 时，"
    "最低 smoke 至少要显式执行 `PYTHONPATH=. .venv/bin/python -m "
    "tools.check_layering --baseline tools/baselines/check_layering.txt`、"
    "`PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths "
    "services/tgbot/usecases.py`、`PYTHONPATH=. .venv/bin/python -m "
    "tools.scan_swallowed_exceptions --brief --paths services/crawler/usecases.py`，"
    "并验证 `.venv/bin/pre-commit run check-layering-baseline --all-files` 可达。"
)
EXCEPTION_LOCAL_ENV_SECTION_HEADING = "### 本地环境异常与 repo-local fallback"
EXCEPTION_VENV_MISSING_LINE = "- `.venv` 缺失属于 `本地环境异常`；这里只能显式失败并提示先执行 bootstrap，不允许临时降级到任意系统 Python。"
EXCEPTION_PYTHON_M_FALLBACK_LINE = (
    "- 如果 `.venv` 已存在但某个 hook 二进制暂时不可用，可以继续使用 `PYTHONPATH=. .venv/bin/python -m ...` 临时直调对应护栏命令排查。"
)
EXCEPTION_FALLBACK_BOUNDARY_LINE = (
    "- 这种 `python -m` 直调只算 fallback，不得扩散成新的长期入口；现行 repo-local 入口仍以 `.venv/bin/...` 和 `.venv/bin/pre-commit ...` 为准。"
)
GOVERNANCE_SMOKE_EXPECTED_LINE = (
    "- 命中 `workflow-only`、`pre-commit-only`，或出现 `Git 基线异常` / `本地环境异常` 时，"
    f"最低 smoke 至少要显式执行 `{CHECK_LAYERING_BASELINE_COMMAND}`、"
    f"`{CHECK_MODULARITY_STAGED_COMMAND} services/tgbot/usecases.py`、"
    f"`{SCAN_SWALLOWED_EXCEPTIONS_STAGED_COMMAND} services/crawler/usecases.py`，"
    "并验证 `.venv/bin/pre-commit run check-layering-baseline --all-files` 可达。"
)
GOVERNANCE_SCAN_CHANGED_ONLY_EXPECTED_LINE = f"- 可以使用 `{SCAN_SWALLOWED_EXCEPTIONS_BASE_COMMAND} --changed-only --brief`。"
GOVERNANCE_SCAN_EXPLICIT_PATHS_EXPECTED_LINE = f"- 对静默异常扫描使用 `{SCAN_SWALLOWED_EXCEPTIONS_BASE_COMMAND} --paths <显式目录>`。"
GOVERNANCE_STRICT_HOTSPOT_EXPECTED_LINE = f"- 运行 strict hotspot `{CHECK_MODULARITY_STAGED_COMMAND} ...`。"
EXCEPTION_SCAN_TOOLING_INTRO_LINE = "使用扫描工具查找需要迁移的代码："
EXCEPTION_SCAN_CHANGED_ONLY_INTRO_LINE = "只检查当前改动文件时，推荐使用："
EXCEPTION_SCAN_GIT_BASELINE_INTRO_LINE = (
    "如果出现 `git status` 大面积 `??`、`git ls-files` 明显异常、或者 linked worktree "
    "元数据错位等`Git 基线异常`，就不要迷信 `--changed-only` 了。这时应该切到显式路径模式，"
    "并优先覆盖 strict hotspot："
)
SCAN_SWALLOWED_EXCEPTIONS_CHANGED_ONLY_COMMAND = f"{SCAN_SWALLOWED_EXCEPTIONS_BASE_COMMAND} --changed-only --brief"
EXCEPTION_SCAN_PATHS_BLOCK_LINES = [
    f"{SCAN_SWALLOWED_EXCEPTIONS_STAGED_COMMAND} \\",
    "  tg_bot/features/cloud115 \\",
    "  douban_hotlist \\",
    "  application/usecases/share_resolver \\",
    "  integrations/share115 \\",
    "  notifier \\",
    "  services/tgbot \\",
    "  crawler \\",
    "  admin",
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


def _bash_block_lines_after(doc_path: Path, anchor_line: str) -> list[str]:
    content = _read(doc_path)
    anchor_index = content.index(anchor_line)
    block_start = content.index("```bash", anchor_index)
    block_end = content.index("```", block_start + len("```bash"))
    block = content[block_start + len("```bash") : block_end]
    return [line for line in block.strip().splitlines()]


def _local_repo_hooks() -> dict[str, dict[str, Any]]:
    config = _load_yaml(PRE_COMMIT_CONFIG)
    for repo in config["repos"]:
        if repo.get("repo") == "local":
            return {hook["id"]: hook for hook in repo["hooks"]}
    raise AssertionError("未找到 local hooks")


def _strict_hotspot_ci_step() -> dict[str, Any]:
    return _named_step(_job(_load_yaml(CI_WORKFLOW), "lint"), "Modularity guardrail (strict hotspots)")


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


def _ci_full_build_command_run_script() -> str:
    return _named_step(_job(_load_yaml(CI_FULL_WORKFLOW), "tests"), "Build pytest command")["run"]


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


def _render_ci_full_build_command_script(detect_outputs: dict[str, str]) -> str:
    run_script = _ci_full_build_command_run_script()
    replacements = {
        "${{ needs.changes.outputs.tests_only }}": detect_outputs["tests_only"],
        "${{ needs.changes.outputs.run_unit }}": detect_outputs["run_unit"],
        "${{ needs.changes.outputs.run_integration }}": detect_outputs["run_integration"],
        "${{ needs.changes.outputs.run_contract }}": detect_outputs["run_contract"],
        "${{ needs.changes.outputs.run_property }}": detect_outputs["run_property"],
        "${{ needs.changes.outputs.unit_pytest_targets }}": detect_outputs.get("unit_pytest_targets", ""),
        "${{ needs.changes.outputs.integration_pytest_targets }}": detect_outputs.get("integration_pytest_targets", ""),
        "${{ needs.changes.outputs.contract_pytest_targets }}": detect_outputs.get("contract_pytest_targets", ""),
        "${{ needs.changes.outputs.property_pytest_targets }}": detect_outputs.get("property_pytest_targets", ""),
    }
    for source, target in replacements.items():
        run_script = run_script.replace(source, target)
    return run_script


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


def _run_ci_full_detect_and_build_steps_for_changed_files(
    file_changes: dict[str, tuple[str, str]],
) -> tuple[
    subprocess.CompletedProcess[str],
    dict[str, str],
    subprocess.CompletedProcess[str],
    dict[str, str],
]:
    with TemporaryDirectory() as tmpdir:
        repo = Path(tmpdir)
        detect_output_file = repo / "github_detect_output.txt"
        plan_output_file = repo / "github_plan_output.txt"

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

        detect_output_file.write_text("", encoding="utf-8")
        detect_env = os.environ.copy()
        detect_env.update(
            {
                "GITHUB_EVENT_NAME": "push",
                "GITHUB_OUTPUT": str(detect_output_file),
            }
        )
        detect_result = subprocess.run(
            ["bash", "-c", _render_ci_full_detect_script(before_sha, head_sha)],
            cwd=repo,
            capture_output=True,
            text=True,
            env=detect_env,
        )
        detect_outputs = {}
        for line in detect_output_file.read_text(encoding="utf-8").splitlines():
            key, value = line.split("=", 1)
            detect_outputs[key] = value

        plan_output_file.write_text("", encoding="utf-8")
        plan_env = os.environ.copy()
        plan_env.update(
            {
                "FORCE_FULL": "false",
                "GITHUB_OUTPUT": str(plan_output_file),
            }
        )
        plan_result = subprocess.run(
            ["bash", "-c", _render_ci_full_build_command_script(detect_outputs)],
            cwd=repo,
            capture_output=True,
            text=True,
            env=plan_env,
        )
        plan_outputs = {}
        for line in plan_output_file.read_text(encoding="utf-8").splitlines():
            key, value = line.split("=", 1)
            plan_outputs[key] = value

    return detect_result, detect_outputs, plan_result, plan_outputs


def _pytest_targets_from_command(command: str) -> list[str]:
    return [token for token in shlex.split(command) if token == "pytest" or not token.startswith("-")][1:]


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
        ["tests/unit"],
        id="unit-suite-only",
    ),
    pytest.param(
        {
            "tests/test_crawler_state_contract.py": (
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
        ["tests/test_crawler_state_contract.py"],
        id="root-level-unit-file-runs-directly",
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
        ["tests/integration"],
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
        ["tests/contract"],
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
        ["tests/property"],
        id="property-suite-only",
    ),
    pytest.param(
        {
            "tests/test_api_response_properties.py": (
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
        ["tests/test_api_response_properties.py"],
        id="root-level-property-file-runs-directly",
    ),
]


CI_FULL_BUILD_COMMAND_EDGE_CASES = [
    pytest.param(
        {
            "core/main_full_mixed_unit.py": ("VALUE = 1\n", "VALUE = 2\n"),
            "tests/test_crawler_state_contract.py": (
                "def test_old():\n    assert True\n",
                "def test_new():\n    assert True\n",
            ),
        },
        {
            "docs_only": "false",
            "ci_only": "false",
            "tests_only": "false",
            "run_lint": "true",
            "run_unit": "true",
            "run_integration": "true",
            "run_contract": "true",
            "run_property": "true",
        },
        [
            "tests/unit",
            "tests/test_crawler_state_contract.py",
            "tests/integration",
            "tests/contract",
            "tests/property",
        ],
        [],
        id="mixed-code-and-root-level-unit-keep-direct-target",
    ),
    pytest.param(
        {
            "core/main_full_mixed_property.py": ("VALUE = 1\n", "VALUE = 2\n"),
            "tests/test_api_response_properties.py": (
                "def test_old():\n    assert True\n",
                "def test_new():\n    assert True\n",
            ),
        },
        {
            "docs_only": "false",
            "ci_only": "false",
            "tests_only": "false",
            "run_lint": "true",
            "run_unit": "true",
            "run_integration": "true",
            "run_contract": "true",
            "run_property": "true",
        },
        [
            "tests/unit",
            "tests/integration",
            "tests/contract",
            "tests/property",
            "tests/test_api_response_properties.py",
        ],
        [],
        id="mixed-code-and-root-level-property-keep-direct-target",
    ),
    pytest.param(
        {"tests/conftest.py": ("VALUE = 1\n", "VALUE = 2\n")},
        {
            "docs_only": "false",
            "ci_only": "false",
            "tests_only": "true",
            "run_lint": "true",
            "run_unit": "true",
            "run_integration": "true",
            "run_contract": "true",
            "run_property": "true",
        },
        ["tests/unit", "tests/integration", "tests/contract", "tests/property"],
        ["tests/conftest.py"],
        id="helper-only-conftest-falls-back-to-broad-suite",
    ),
    pytest.param(
        {"tests/__init__.py": ("VALUE = 1\n", "VALUE = 2\n")},
        {
            "docs_only": "false",
            "ci_only": "false",
            "tests_only": "true",
            "run_lint": "true",
            "run_unit": "true",
            "run_integration": "true",
            "run_contract": "true",
            "run_property": "true",
        },
        ["tests/unit", "tests/integration", "tests/contract", "tests/property"],
        ["tests/__init__.py"],
        id="helper-only-package-init-falls-back-to-broad-suite",
    ),
    pytest.param(
        {"tests/snapshot_utils.py": ("VALUE = 1\n", "VALUE = 2\n")},
        {
            "docs_only": "false",
            "ci_only": "false",
            "tests_only": "true",
            "run_lint": "true",
            "run_unit": "true",
            "run_integration": "true",
            "run_contract": "true",
            "run_property": "true",
        },
        ["tests/unit", "tests/integration", "tests/contract", "tests/property"],
        ["tests/snapshot_utils.py"],
        id="helper-only-snapshot-utils-falls-back-to-broad-suite",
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
        assert "不是主标签裁决" in content or "不是先挑一个主标签拍板" in content, doc_path.name


def test_docs_publish_git_and_local_env_fallback_rules() -> None:
    combined = "\n".join(_read(doc_path) for doc_path in (CI_DOC, GOVERNANCE_LEDGER, EXCEPTION_HANDLING))
    missing = [marker for marker in REQUIRED_FALLBACK_MARKERS if marker not in combined]
    assert not missing, missing


def test_ci_strategy_uses_repo_local_pre_commit_examples_and_paths_fallback() -> None:
    content = _read(CI_DOC)
    assert CI_REPO_LOCAL_PRECOMMIT_ENTRY_LINE in content
    assert CI_LOCAL_ENV_FALLBACK_LINE in content
    assert CI_GIT_BASELINE_PATHS_FALLBACK_LINE in content
    assert (
        _bash_block_lines_after(
            CI_DOC,
            CI_PRECOMMIT_BOOTSTRAP_INTRO_LINE,
        )
        == CI_PRECOMMIT_BOOTSTRAP_COMMANDS
    )
    assert "\npre-commit install\n" not in content
    assert "\npre-commit run --all-files\n" not in content
    assert "PYTHONPATH=. python -m tools.check_layering" not in content
    assert "PYTHONPATH=. python -m tools.check_modularity" not in content
    assert "PYTHONPATH=. python -m tools.scan_swallowed_exceptions" not in content


def test_governance_ledger_publishes_active_gate_fallback_smoke_boundary() -> None:
    content = _read(GOVERNANCE_LEDGER)
    assert GOVERNANCE_ACTIVE_GATE_FALLBACK_BOUNDARY_LINE in content
    assert GOVERNANCE_WORKFLOW_PRECOMMIT_SMOKE_LINE in content
    assert GOVERNANCE_SCAN_CHANGED_ONLY_LINE in content
    assert GOVERNANCE_SCAN_EXPLICIT_PATHS_LINE in content
    assert GOVERNANCE_WORKFLOW_PRECOMMIT_SMOKE_LINE == GOVERNANCE_SMOKE_EXPECTED_LINE
    assert GOVERNANCE_SCAN_CHANGED_ONLY_LINE == GOVERNANCE_SCAN_CHANGED_ONLY_EXPECTED_LINE
    assert GOVERNANCE_SCAN_EXPLICIT_PATHS_LINE == GOVERNANCE_SCAN_EXPLICIT_PATHS_EXPECTED_LINE


def test_governance_ledger_publishes_strict_hotspot_repo_local_command() -> None:
    content = _read(GOVERNANCE_LEDGER)
    assert GOVERNANCE_STRICT_HOTSPOT_COMMAND_LINE in content
    assert GOVERNANCE_STRICT_HOTSPOT_COMMAND_LINE == GOVERNANCE_STRICT_HOTSPOT_EXPECTED_LINE


def test_exception_handling_publishes_repo_local_env_failure_boundary() -> None:
    content = _read(EXCEPTION_HANDLING)
    assert EXCEPTION_LOCAL_ENV_SECTION_HEADING in content
    assert EXCEPTION_VENV_MISSING_LINE in content
    assert EXCEPTION_PYTHON_M_FALLBACK_LINE in content
    assert EXCEPTION_FALLBACK_BOUNDARY_LINE in content
    assert _bash_block_lines_after(
        EXCEPTION_HANDLING,
        EXCEPTION_SCAN_TOOLING_INTRO_LINE,
    ) == [SCAN_SWALLOWED_EXCEPTIONS_BASE_COMMAND]
    assert _bash_block_lines_after(
        EXCEPTION_HANDLING,
        EXCEPTION_SCAN_CHANGED_ONLY_INTRO_LINE,
    ) == [SCAN_SWALLOWED_EXCEPTIONS_CHANGED_ONLY_COMMAND]
    assert (
        _bash_block_lines_after(
            EXCEPTION_HANDLING,
            EXCEPTION_SCAN_GIT_BASELINE_INTRO_LINE,
        )
        == EXCEPTION_SCAN_PATHS_BLOCK_LINES
    )


def test_repo_local_hook_entries_match_task4_contract_truth_source() -> None:
    hooks = _local_repo_hooks()
    for hook_id, expected_entry in REPO_LOCAL_HOOK_ENTRY_CONTRACT.items():
        assert hooks[hook_id]["entry"] == expected_entry, (hook_id, hooks[hook_id]["entry"])


def test_strict_hotspot_registry_is_shared_by_ci_and_pre_commit() -> None:
    strict_step = _strict_hotspot_ci_step()
    hooks = _local_repo_hooks()
    strict_hook = hooks["check-modularity-strict-hotspots"]

    assert "python -m tools.guardrail_targets check-modularity" in strict_step["run"]
    assert "tools.check_modularity --paths" not in strict_step["run"]
    assert strict_hook["entry"] == "env PYTHONPATH=. .venv/bin/python -m tools.guardrail_targets pre-commit-check-modularity"
    assert "files" not in strict_hook
    assert "args" not in strict_hook


def test_ci_strategy_publishes_main_full_suite_routing_contract() -> None:
    content = _read(CI_DOC)
    assert MAIN_FULL_NOT_A_MERGE_GATE_LINE in content
    assert MAIN_FULL_SUITE_ROUTING_LINE in content
    assert MAIN_FULL_ROOT_LEVEL_TESTS_LINE in content
    assert MAIN_FULL_TEST_SUPPORT_LINE in content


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
