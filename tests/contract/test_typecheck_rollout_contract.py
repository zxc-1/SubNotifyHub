from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

import tools.typecheck_targets as typecheck_targets

ROOT = Path(__file__).resolve().parents[2]


def test_all_workflows_use_shared_typecheck_runner_contract() -> None:
    for workflow_path in (
        ".github/workflows/ci.yml",
        ".github/workflows/ci-full.yml",
        ".github/workflows/ci-nightly.yml",
    ):
        rendered = json.dumps(_load_yaml(Path(workflow_path)))
        assert "python -m tools.typecheck_targets run-pyright phase1" in rendered


def test_phase1_runner_contract_keeps_scope_boundary_stable() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.typecheck_targets",
            "run-mypy",
            "phase1",
            "--report-json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    payload = json.loads(result.stdout)
    assert payload["phase"] == "phase1"
    assert payload["scope"] == ["tg_bot/app"]
    assert all(path.startswith("tg_bot/app/") for path in payload["reported_paths"])


def test_typecheck_baseline_registry_declares_paths_for_each_phase() -> None:
    assert typecheck_targets.baseline_path("phase1") == Path("tools/baselines/typecheck_tg_bot_app.txt")
    assert typecheck_targets.baseline_path("phase2") == Path("tools/baselines/typecheck_share_resolver.txt")
    assert typecheck_targets.baseline_path("phase3", cluster="runtime_config") == Path(
        "tools/baselines/typecheck_integrations_runtime_config.txt"
    )


def _load_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
