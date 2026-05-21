import json
import subprocess
import sys
from pathlib import Path

from tools.runtime_policy_targets import (
    ALLOWED_BROAD_CATCH_BOUNDARIES,
    ERROR_CATEGORY_MATRIX,
    ERROR_CLASS_MATRIX,
    FAIL_FAST_BOUNDARIES,
    HANDLING_SEMANTICS,
    INTEGRATION_LANE_MATRIX,
    OWNER_GROUPS,
    REAL_INTEGRATION_GROUPS,
)


def test_runtime_policy_registry_declares_three_error_classes() -> None:
    assert tuple(ERROR_CLASS_MATRIX) == (
        "预期降级异常",
        "兼容层兜底异常",
        "真故障异常",
    )


def test_runtime_policy_registry_declares_three_handling_semantics() -> None:
    assert tuple(HANDLING_SEMANTICS) == (
        "fail-fast",
        "degrade-with-log",
        "best-effort",
    )


def test_runtime_policy_registry_declares_error_categories_and_fail_fast_boundaries() -> None:
    assert tuple(ERROR_CATEGORY_MATRIX) == (
        "validation",
        "network",
        "database",
        "configuration",
        "http_api",
        "integration",
        "state",
    )
    assert tuple(FAIL_FAST_BOUNDARIES) == (
        "bootstrap",
        "configuration_write",
        "authentication",
        "http_api",
        "db_write",
        "plugin_bootstrap",
    )
    assert "http_api" in FAIL_FAST_BOUNDARIES
    assert "db_write" in FAIL_FAST_BOUNDARIES
    assert tuple(ALLOWED_BROAD_CATCH_BOUNDARIES) == (
        "transport",
        "safe_context",
        "http_catch_all",
    )
    assert "db_write" not in ALLOWED_BROAD_CATCH_BOUNDARIES


def test_runtime_policy_registry_does_not_replace_path_level_broad_catch_baseline() -> None:
    source = Path("tools/runtime_policy_targets.py").read_text(encoding="utf-8")
    assert "broad_exception_paths.txt" not in source
    assert "test_no_broad_exception_outside_boundaries.py" not in source
    assert Path("tools/baselines/broad_exception_paths.txt").exists()
    assert Path("tests/contract/test_no_broad_exception_outside_boundaries.py").exists()


def test_runtime_policy_registry_declares_owner_taxonomy_for_real_integrations() -> None:
    assert tuple(OWNER_GROUPS) == (
        "entry / router",
        "workflow / orchestrator",
        "domain policy",
        "adapter / infrastructure",
        "state / persistence",
    )
    assert OWNER_GROUPS["entry / router"]
    assert OWNER_GROUPS["workflow / orchestrator"]
    assert OWNER_GROUPS["domain policy"]
    assert OWNER_GROUPS["adapter / infrastructure"]
    assert OWNER_GROUPS["state / persistence"]
    assert set(REAL_INTEGRATION_GROUPS) == {
        "share-entry",
        "crawler-main-loop",
        "notifier-worker",
        "plugin-bootstrap",
        "forward-bridge",
        "netdisk-rapid",
    }
    assert INTEGRATION_LANE_MATRIX["share-entry"] == "pr_gate_smoke"
    assert INTEGRATION_LANE_MATRIX["notifier-worker"] == "pr_gate_smoke"
    assert INTEGRATION_LANE_MATRIX["crawler-main-loop"] == "main_full"
    assert INTEGRATION_LANE_MATRIX["plugin-bootstrap"] == "main_full"
    assert INTEGRATION_LANE_MATRIX["forward-bridge"] == "main_full"
    assert INTEGRATION_LANE_MATRIX["netdisk-rapid"] == "pr_gate_smoke"


def _emit_targets_for_lane(lane: str) -> list[str]:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.runtime_policy_targets",
            "emit-integration-targets",
            lane,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    return result.stdout.strip().splitlines()


def _plan_main_full_outputs_for_path(path: str) -> dict[str, str]:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.guardrail_targets",
            "plan-main-full",
            "--changed-path",
            path,
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    payload = json.loads(result.stdout)
    outputs = payload["outputs"]
    assert isinstance(outputs, dict)
    return {str(key): str(value) for key, value in outputs.items()}


def test_runtime_policy_registry_cli_emits_pr_gate_targets_for_lane() -> None:
    assert _emit_targets_for_lane("pr_gate_smoke") == [
        "tests/integration/test_tg_share_entry_flow.py",
        "tests/integration/test_notifier_worker_runtime_flow.py",
        "tests/integration/test_netdisk_rapid_fake_server.py",
    ]


def test_runtime_policy_registry_cli_emits_cumulative_main_full_targets_for_lane() -> None:
    assert _emit_targets_for_lane("main_full") == [
        "tests/integration/test_tg_share_entry_flow.py",
        "tests/integration/test_notifier_worker_runtime_flow.py",
        "tests/integration/test_crawler_main_loop_flow.py",
        "tests/integration/test_plugin_bootstrap_flow.py",
        "tests/integration/test_forward_bridge_subscription_flow.py",
        "tests/integration/test_netdisk_rapid_fake_server.py",
    ]


def test_runtime_policy_registry_cli_emits_all_nightly_targets_for_lane() -> None:
    assert _emit_targets_for_lane("nightly_full") == [
        "tests/integration/test_tg_share_entry_flow.py",
        "tests/integration/test_notifier_worker_runtime_flow.py",
        "tests/integration/test_crawler_main_loop_flow.py",
        "tests/integration/test_plugin_bootstrap_flow.py",
        "tests/integration/test_forward_bridge_subscription_flow.py",
        "tests/integration/test_netdisk_rapid_fake_server.py",
    ]


def test_runtime_policy_workflows_consume_lane_registry_targets() -> None:
    ci_text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    ci_full_text = Path(".github/workflows/ci-full.yml").read_text(encoding="utf-8")
    ci_nightly_text = Path(".github/workflows/ci-nightly.yml").read_text(encoding="utf-8")
    guardrail_targets_text = Path("tools/guardrail_targets.py").read_text(encoding="utf-8")

    assert "python -m tools.guardrail_targets pr-gate-targeted-integration --stage integration" in ci_text
    assert 'iter_integration_targets_for_lane("pr_gate_smoke")' in guardrail_targets_text
    assert "python -m tools.guardrail_targets plan-main-full" in ci_full_text
    assert "python -m tools.runtime_policy_targets emit-integration-targets nightly_full" in ci_nightly_text

    main_full_outputs = _plan_main_full_outputs_for_path("crawler/runtime.py")
    assert main_full_outputs["run_integration"] == "true"
    assert main_full_outputs["integration_pytest_targets"].split() == _emit_targets_for_lane("main_full")
