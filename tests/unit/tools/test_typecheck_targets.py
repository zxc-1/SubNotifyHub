from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import tools.typecheck_targets as typecheck_targets


def test_typecheck_targets_declares_three_phases() -> None:
    assert typecheck_targets.TYPECHECK_STRICT_TARGETS["phase1"] == ("tg_bot/app",)
    assert typecheck_targets.TYPECHECK_STRICT_TARGETS["phase2"] == ("application/usecases/share_resolver",)
    assert typecheck_targets.phase3_cluster_names() == (
        "runtime_config",
        "cloud115_cd2",
        "share115",
        "tmdb_match",
    )


def test_typecheck_targets_exposes_pyright_and_mypy_views_from_same_scope() -> None:
    assert typecheck_targets.pyright_paths("phase1") == ("tg_bot/app",)
    assert typecheck_targets.mypy_paths("phase1") == ("tg_bot/app",)


def test_build_pyright_plan_uses_targeted_strict_contract() -> None:
    plan = typecheck_targets.build_pyright_plan("phase1")
    assert plan["paths"] == ["tg_bot/app"]
    assert plan["typeCheckingMode"] == "strict"
    assert plan["scope_only"] is True


def test_phase3_clusters_map_to_explicit_paths() -> None:
    assert typecheck_targets.phase3_paths("runtime_config") == (
        "integrations/cloud115/runtime_config.py",
        "integrations/tmdb_match/runtime_config.py",
    )


def test_mypy_runner_contract_freezes_import_bleed_guard() -> None:
    command = typecheck_targets.build_mypy_command("phase1")
    assert "--follow-imports=silent" in command


def test_baseline_paths_and_snapshot_format_are_stable() -> None:
    assert typecheck_targets.baseline_path("phase1") == Path("tools/baselines/typecheck_tg_bot_app.txt")
    assert typecheck_targets.baseline_path("phase2") == Path("tools/baselines/typecheck_share_resolver.txt")
    assert typecheck_targets.pyright_baseline_path("phase2") == Path("tools/baselines/pyright_share_resolver.txt")
    assert typecheck_targets.baseline_path("phase3", cluster="runtime_config") == Path("tools/baselines/typecheck_integrations_runtime_config.txt")
    payload = typecheck_targets.snapshot_payload(
        "phase1",
        diagnostics=[
            {"path": "tg_bot/app/dispatch_message.py", "line": 600, "code": "arg-type", "message": "bad int coercion"},
        ],
    )
    assert payload == {
        "phase": "phase1",
        "cluster": None,
        "scope": ["tg_bot/app"],
        "fingerprints": [
            {
                "path": "tg_bot/app/dispatch_message.py",
                "code": "arg-type",
                "message": "bad int coercion",
            }
        ],
    }


def test_emit_targets_reports_pyright_baseline_for_phase2_freeze() -> None:
    payload = typecheck_targets.emit_targets("phase2")

    assert payload["baseline_path"] == "tools/baselines/typecheck_share_resolver.txt"
    assert payload["pyright_baseline_path"] == "tools/baselines/pyright_share_resolver.txt"


def test_snapshot_payload_sorts_and_dedupes_fingerprints() -> None:
    payload = typecheck_targets.snapshot_payload(
        "phase1",
        diagnostics=[
            {"path": "tg_bot/app/dispatcher.py", "line": 363, "code": "arg-type", "message": "wrong key"},
            {"path": "tg_bot/app/dispatch_message.py", "line": 600, "code": "arg-type", "message": "bad int coercion"},
            {"path": "tg_bot/app/dispatcher.py", "line": 999, "code": "arg-type", "message": "wrong key"},
        ],
    )
    assert payload["fingerprints"] == [
        {"path": "tg_bot/app/dispatch_message.py", "code": "arg-type", "message": "bad int coercion"},
        {"path": "tg_bot/app/dispatcher.py", "code": "arg-type", "message": "wrong key"},
    ]


def test_compare_against_baseline_reports_added_fingerprints() -> None:
    diff = typecheck_targets.compare_against_baseline(
        baseline_payload={
            "phase": "phase1",
            "cluster": None,
            "scope": ["tg_bot/app"],
            "fingerprints": [
                {"path": "tg_bot/app/dispatch_message.py", "code": "arg-type", "message": "bad int coercion"},
            ],
        },
        current_payload={
            "phase": "phase1",
            "cluster": None,
            "scope": ["tg_bot/app"],
            "fingerprints": [
                {"path": "tg_bot/app/dispatch_message.py", "code": "arg-type", "message": "bad int coercion"},
                {"path": "tg_bot/app/dispatcher.py", "code": "arg-type", "message": "wrong key"},
            ],
        },
    )
    assert diff["added"] == [
        {"path": "tg_bot/app/dispatcher.py", "code": "arg-type", "message": "wrong key"},
    ]
    assert diff["removed"] == []


def test_check_pyright_baseline_reports_added_fingerprints(monkeypatch) -> None:
    baseline = {
        "phase": "phase2",
        "cluster": None,
        "scope": ["application/usecases/share_resolver"],
        "fingerprints": [
            {
                "path": "application/usecases/share_resolver/old.py",
                "code": "reportMissingParameterType",
                "message": "old debt",
            }
        ],
    }
    current = {
        "phase": "phase2",
        "cluster": None,
        "scope": ["application/usecases/share_resolver"],
        "diagnostics": [
            {
                "path": "application/usecases/share_resolver/old.py",
                "code": "reportMissingParameterType",
                "message": "old debt",
            },
            {
                "path": "application/usecases/share_resolver/new.py",
                "code": "reportMissingParameterType",
                "message": "new debt",
            },
        ],
    }

    monkeypatch.setattr(typecheck_targets, "_load_pyright_baseline", lambda phase, cluster=None: baseline)
    monkeypatch.setattr(typecheck_targets, "_pyright_payload", lambda phase, cluster=None: (current, 1))

    payload, exit_code = typecheck_targets.check_pyright_baseline("phase2")

    assert exit_code == 1
    assert payload["diff"]["added"] == [
        {
            "path": "application/usecases/share_resolver/new.py",
            "code": "reportMissingParameterType",
            "message": "new debt",
        }
    ]


def test_check_pyright_baseline_ignores_localized_message_drift(monkeypatch) -> None:
    baseline = {
        "phase": "phase2",
        "cluster": None,
        "scope": ["application/usecases/share_resolver"],
        "fingerprints": [
            {
                "path": "application/usecases/share_resolver/old.py",
                "code": "reportPrivateUsage",
                "message": '"_helper" is private and used outside of the module in which it is declared',
            }
        ],
    }
    current = {
        "phase": "phase2",
        "cluster": None,
        "scope": ["application/usecases/share_resolver"],
        "diagnostics": [
            {
                "path": "application/usecases/share_resolver/old.py",
                "code": "reportPrivateUsage",
                "message": "“_helper”是专用的，在声明它的模块外部使用",
            },
        ],
    }

    monkeypatch.setattr(typecheck_targets, "_load_pyright_baseline", lambda phase, cluster=None: baseline)
    monkeypatch.setattr(typecheck_targets, "_pyright_payload", lambda phase, cluster=None: (current, 1))

    payload, exit_code = typecheck_targets.check_pyright_baseline("phase2")

    assert exit_code == 0
    assert payload["diff"] == {"added": [], "removed": []}


def test_lane_phase_promotions_upgrade_ci_full_to_phase2_and_nightly_to_phase3_clusters() -> None:
    assert typecheck_targets.LANE_PHASE_PROMOTIONS["ci"] == ("phase1", "phase2")
    assert typecheck_targets.LANE_PHASE_PROMOTIONS["ci-full"] == ("phase1", "phase2")
    assert typecheck_targets.LANE_PHASE_PROMOTIONS["nightly"] == ("phase1", "phase2", "phase3")
    assert typecheck_targets.promoted_phase3_clusters("ci-full") == ()
    assert typecheck_targets.completed_phase3_cluster_names() == ("runtime_config", "cloud115_cd2", "share115", "tmdb_match")
    assert typecheck_targets.promoted_phase3_clusters("nightly") == ("runtime_config", "cloud115_cd2", "share115", "tmdb_match")


def test_pyright_runner_contract_analyzes_targeted_files_for_phase3_cluster() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.typecheck_targets",
            "run-pyright",
            "phase3",
            "--cluster",
            "runtime_config",
            "--report-json",
        ],
        cwd=typecheck_targets.ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    payload = json.loads(result.stdout)
    assert payload["phase"] == "phase3"
    assert payload["cluster"] == "runtime_config"
    assert payload["summary"]["filesAnalyzed"] > 0
