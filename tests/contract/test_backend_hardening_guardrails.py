from __future__ import annotations

from pathlib import Path

import yaml

from tools import guardrail_manifest, guardrail_targets

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = PROJECT_ROOT / ".github/workflows/ci.yml"


def _load_ci_workflow() -> dict:
    return yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))


def _job(workflow: dict, name: str) -> dict:
    return workflow["jobs"][name]


def _named_step(job: dict, name: str) -> dict:
    for step in job["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"未找到 step: {name}")


def test_backend_hardening_contracts_are_in_pr_guardrail_bundle() -> None:
    targets = set(guardrail_manifest.CONTRACT_GUARDRAIL_TESTS)

    required = {
        "tests/contract/test_admin_auth_surface_contract.py",
        "tests/contract/test_backend_fail_open_risk_register.py",
        "tests/contract/test_backend_hardening_guardrails.py",
    }

    missing = sorted(required - targets)
    assert missing == []


def test_backend_hardening_strict_hotspots_are_registered() -> None:
    hotspots = set(guardrail_manifest.STRICT_HOTSPOT_PATHS)

    required = {
        "tg_bot/app/dispatch_message.py",
        "tg_bot/features/share/callbacks.py",
        "application/usecases/share_resolver/hints/hints_support.py",
    }

    missing = sorted(required - hotspots)
    assert missing == []


def test_pr_gate_runs_full_swallowed_exception_scan_not_changed_only_only() -> None:
    lint_job = _job(_load_ci_workflow(), "lint")
    step = _named_step(lint_job, "Swallowed exception gate (full scan)")
    run_script = step["run"]
    stage_source = Path(guardrail_targets.__file__).read_text(encoding="utf-8")

    assert "python -m tools.guardrail_targets pr-gate-lint --stage swallowed-exceptions" in run_script
    assert '"tools.scan_swallowed_exceptions", "--summary"' in stage_source
    assert '"--changed-only"' not in stage_source
