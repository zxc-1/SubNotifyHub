from __future__ import annotations

import importlib
import re
from pathlib import Path
from typing import Any

import yaml

from tests.contract.test_engineering_guardrails_rollout_contract import (
    _extract_changes_job_detect_script,
    _run_detect_step_for_changed_files,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]

CI_WORKFLOW = PROJECT_ROOT / ".github/workflows/ci.yml"
PRECOMMIT = PROJECT_ROOT / ".pre-commit-config.yaml"
CI_DOC = PROJECT_ROOT / "docs/CI_LAYERED_STRATEGY.md"
EXCEPTION_DOC = PROJECT_ROOT / "docs/EXCEPTION_HANDLING.md"
GOVERNANCE_LEDGER = PROJECT_ROOT / "docs/GOVERNANCE_LEDGER.md"

REAL_HEAT_HOTSPOTS = [
    "tg_bot/features/share/callbacks.py",
    "tg_bot/common/parser_share.py",
    "core/logging/logging_setup.py",
    "services/dedup/factory.py",
]


def _guardrail_manifest_module():
    return importlib.import_module("tools.guardrail_manifest")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _load_ci_workflow() -> dict[str, Any]:
    return yaml.safe_load(_read(CI_WORKFLOW))


def _job(workflow: dict[str, Any], name: str) -> dict[str, Any]:
    return workflow["jobs"][name]


def _named_step(job: dict[str, Any], name: str) -> dict[str, Any]:
    for step in job["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"未找到 step: {name}")


def _step_by_id(job: dict[str, Any], step_id: str) -> dict[str, Any]:
    for step in job["steps"]:
        if step.get("id") == step_id:
            return step
    raise AssertionError(f"未找到 step id={step_id}")


def _evaluate_github_if(condition: str, outputs: dict[str, str]) -> bool:
    expression = condition.replace("&&", " and ").replace("||", " or ")
    for key, value in outputs.items():
        expression = expression.replace(f"needs.changes.outputs.{key}", repr(value))
    return bool(eval(expression, {"__builtins__": {}}, {}))


def _markdown_section(content: str, heading: str) -> str:
    anchor = content.index(heading)
    tail = content[anchor:]
    next_heading = tail.find("\n## ", len(heading))
    return tail if next_heading == -1 else tail[:next_heading]


def _ledger_strict_hotspot_paths() -> list[str]:
    section = _markdown_section(_read(GOVERNANCE_LEDGER), "## strict hotspot bundle")
    bundle_block = section.split("这组路径必须与以下位置保持同步：", maxsplit=1)[0]
    return re.findall(r"^- `([^`]+)`$", bundle_block, flags=re.MULTILINE)


def _local_repo_hooks() -> dict[str, dict[str, Any]]:
    config = yaml.safe_load(_read(PRECOMMIT))
    for repo in config["repos"]:
        if repo.get("repo") == "local":
            return {hook["id"]: hook for hook in repo["hooks"]}
    raise AssertionError("未找到 local hooks")


def test_governance_ledger_exists_and_defines_required_rules() -> None:
    assert GOVERNANCE_LEDGER.exists(), "docs/GOVERNANCE_LEDGER.md 必须存在，用于记录本轮治理台账规则"
    content = _read(GOVERNANCE_LEDGER)

    required_markers = [
        "每个 PR 必须声明",
        "风险类型",
        "keep",
        "remove-later",
        "dead-candidate",
        "strict hotspot",
        "Git 基线异常",
        "changed-only",
        "broad-exception contract",
        "已进入 PR gate",
        "guardrail truth source",
        "tests / unit-fast",
    ]

    missing = [marker for marker in required_markers if marker not in content]
    assert not missing, f"GOVERNANCE_LEDGER 缺少关键治理规则: {missing}"


def test_strict_hotspot_machine_truth_source_is_shared_by_ci_and_precommit() -> None:
    lint_job = _job(_load_ci_workflow(), "lint")
    strict_step = _named_step(lint_job, "Modularity guardrail (strict hotspots)")
    hooks = _local_repo_hooks()
    strict_hook = hooks["check-modularity-strict-hotspots"]

    assert "python -m tools.guardrail_targets pr-gate-lint --stage modularity-strict-hotspots" in strict_step["run"]
    assert "tools.check_modularity --paths" not in strict_step["run"]
    assert strict_hook["entry"] == "env PYTHONPATH=. .venv/bin/python -m tools.guardrail_targets pre-commit-check-modularity"
    assert "files" not in strict_hook
    assert "args" not in strict_hook


def test_governance_ledger_declares_strict_hotspot_registry_ownership() -> None:
    section = _markdown_section(_read(GOVERNANCE_LEDGER), "## strict hotspot bundle")

    assert "tools/guardrail_manifest.py::STRICT_HOTSPOT_PATHS" in section
    assert "owner" in section
    assert "CI" in section
    assert "pre-commit" in section
    assert "contract" in section
    assert "不再要求 docs 保存路径副本" in section
    assert not _ledger_strict_hotspot_paths()


def test_ci_strategy_points_strict_hotspot_docs_to_shared_registry() -> None:
    section = _markdown_section(_read(CI_DOC), "## 本地热点治理")

    assert "tools/guardrail_manifest.py::STRICT_HOTSPOT_PATHS" in section
    assert "registry" in section
    assert "owner scope" in section
    assert "不能另存路径副本" in section


def test_real_heat_hotspots_are_synced_across_guardrail_surfaces() -> None:
    strict_hotspot_paths = _guardrail_manifest_module().STRICT_HOTSPOT_PATHS
    missing_in_registry = [path for path in REAL_HEAT_HOTSPOTS if path not in strict_hotspot_paths]
    assert not missing_in_registry, f"共享 strict hotspot registry 缺少真实热区路径: {missing_in_registry}"

    ci_doc_section = _markdown_section(_read(CI_DOC), "## 三期对齐锁门")
    ledger_section = _markdown_section(_read(GOVERNANCE_LEDGER), "## strict hotspot bundle")
    sources = {
        "docs/CI_LAYERED_STRATEGY.md#三期对齐锁门": ci_doc_section,
        "docs/GOVERNANCE_LEDGER.md#strict hotspot bundle": ledger_section,
    }

    for label, content in sources.items():
        assert "registry" in content or "tools/guardrail_manifest.py::STRICT_HOTSPOT_PATHS" in content, label
        assert "owner" in content or "真实热区补锁" in content, label


def test_exception_doc_explains_git_baseline_anomaly_fallback() -> None:
    content = _read(EXCEPTION_DOC)

    required_markers = [
        "--changed-only",
        "--paths",
        "Git 基线异常",
        "strict hotspot",
    ]

    missing = [marker for marker in required_markers if marker not in content]
    assert not missing, f"异常处理文档缺少 Git 基线异常时的执行指引: {missing}"


def test_ci_strategy_declares_single_active_layering_truth_source() -> None:
    content = _read(CI_DOC)

    required_markers = [
        "check_layering.py is the only active merge gate.",
        "check_layering_imports.py stays offline until its rules match the live gate.",
        "broad-exception",
        "tools/baselines/broad_exception_paths.txt",
        "docs-only PR 仍按现有策略跳过",
    ]

    missing = [marker for marker in required_markers if marker not in content]
    assert not missing, f"CI 分层策略文档缺少 Task 1 护栏说明: {missing}"


def test_broad_exception_truth_source_changes_are_classified_for_guardrail_jobs() -> None:
    workflow = _load_ci_workflow()
    changes_job = _job(workflow, "changes")

    assert "guardrail_truth_sources" in changes_job["outputs"]

    result, outputs = _run_detect_step_for_changed_files(
        {
            "tools/baselines/broad_exception_paths.txt": ("old\n", "new\n"),
        }
    )

    assert result.returncode == 0, result.stderr or result.stdout
    assert outputs["baseline_surface"] == "true"
    assert outputs["guardrail_truth_sources"] == "true"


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
            "docs/CI_LAYERED_STRATEGY.md": (
                "旧文档\n",
                "旧文档\n## 当前工程门禁分类词表与累积验证\n",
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


def test_pr_gate_contract_step_includes_truth_source_rollout_contract() -> None:
    contract_guardrail_tests = _guardrail_manifest_module().CONTRACT_GUARDRAIL_TESTS
    workflow_text = CI_WORKFLOW.read_text(encoding="utf-8")
    assert "tests/contract/test_guardrail_truth_source_rollout_contract.py" in contract_guardrail_tests
    assert "python -m tools.guardrail_targets pr-gate-contract" in workflow_text


def test_pr_gate_contract_step_consumes_manifest_contract_bundle() -> None:
    contract_guardrail_tests = _guardrail_manifest_module().CONTRACT_GUARDRAIL_TESTS
    run_script = _named_step(
        _job(_load_ci_workflow(), "tests_fast"),
        "Run contract guardrail tests (PR gate)",
    )["run"]
    assert "Run contract guardrail tests (PR gate)" in CI_WORKFLOW.read_text(encoding="utf-8")
    assert "python -m tools.guardrail_targets pr-gate-contract" in run_script

    for target in contract_guardrail_tests:
        assert target not in run_script, f"manifest-owned target 仍被 workflow 手抄: {target}"

    extras = (
        "tests/contract/test_plan3_alignment_contract.py",
        "tests/contract/test_engineering_guardrails_rollout_contract.py",
        "tests/contract/test_governance_phase_d_contract.py",
    )
    pr_gate_targets = _guardrail_manifest_module().iter_pr_gate_contract_targets()
    for target in extras:
        assert target in pr_gate_targets, f"manifest 缺少 PR gate extra contract target: {target}"


def test_tests_fast_job_stays_reachable_for_baseline_only_guardrail_changes() -> None:
    workflow = _load_ci_workflow()
    tests_fast = _job(workflow, "tests_fast")
    condition = tests_fast["if"]

    baseline_only_outputs = {
        "docs_only": "false",
        "python_code": "false",
        "ci_files": "false",
        "guardrail_truth_sources": "true",
    }
    assert _evaluate_github_if(condition, baseline_only_outputs) is True

    docs_only_outputs = {
        "docs_only": "true",
        "python_code": "false",
        "ci_files": "false",
        "guardrail_truth_sources": "false",
    }
    assert _evaluate_github_if(condition, docs_only_outputs) is False
