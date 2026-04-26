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
    expected = {
        ".github/workflows/ci.yml": (
            "python -m tools.typecheck_targets run-pyright phase1",
            "python -m tools.typecheck_targets check-pyright-baseline phase2",
        ),
        ".github/workflows/ci-full.yml": (
            "python -m tools.typecheck_targets run-pyright phase1",
            "python -m tools.typecheck_targets check-pyright-baseline phase2",
        ),
        ".github/workflows/ci-nightly.yml": (
            "python -m tools.typecheck_targets run-pyright phase1",
            "python -m tools.typecheck_targets check-pyright-baseline phase2",
        ),
    }
    for workflow_path, commands in expected.items():
        rendered = json.dumps(_load_yaml(Path(workflow_path)))
        for command in commands:
            assert command in rendered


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
    assert typecheck_targets.pyright_baseline_path("phase2") == Path("tools/baselines/pyright_share_resolver.txt")
    assert typecheck_targets.baseline_path("phase3", cluster="runtime_config") == Path("tools/baselines/typecheck_integrations_runtime_config.txt")


def test_nightly_workflow_promotes_completed_phase3_clusters_from_registry() -> None:
    promoted = typecheck_targets.promoted_phase3_clusters("nightly")
    rendered = json.dumps(_load_yaml(Path(".github/workflows/ci-nightly.yml")))

    assert promoted
    assert promoted == ("runtime_config", "cloud115_cd2", "share115", "tmdb_match")
    assert "python -m tools.typecheck_targets emit-promoted-phase3-clusters nightly" in rendered
    assert "while IFS= read -r cluster; do" in rendered
    assert "python -m tools.typecheck_targets run-pyright phase3 --cluster" in rendered


def test_share115_phase3_sources_do_not_cross_import_private_error_helpers() -> None:
    source = (ROOT / "integrations/share115/share115_client.py").read_text(encoding="utf-8")

    assert "_to_str" not in source
    assert "_parse_errno" not in source
    assert "_looks_like_business_ok" not in source
    assert "_is_retryable_errno" not in source


def test_pr_gate_phase_promotion_matches_registry() -> None:
    rendered = json.dumps(_load_yaml(Path(".github/workflows/ci.yml")))

    assert typecheck_targets.LANE_PHASE_PROMOTIONS["ci"] == ("phase1", "phase2")
    assert "python -m tools.typecheck_targets check-pyright-baseline phase2" in rendered


def _load_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
