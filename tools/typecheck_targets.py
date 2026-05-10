"""共享 pyright / mypy strict scope registry 与 baseline runner。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Sequence

TYPECHECK_STRICT_TARGETS: dict[str, tuple[str, ...]] = {
    "phase1": ("tg_bot/app",),
    "phase2": ("application/usecases/share_resolver",),
}

PHASE3_CLUSTER_TARGETS: dict[str, tuple[str, ...]] = {
    "runtime_config": (
        "integrations/cloud115/runtime_config.py",
        "integrations/tmdb_match/runtime_config.py",
    ),
    "cloud115_cd2": (
        "integrations/cloud115/client.py",
        "integrations/cd2_offline_flow.py",
    ),
    "share115": (
        "integrations/share115/share115_client.py",
        "integrations/share115/share115_resolve_helpers.py",
    ),
    "tmdb_match": (
        "integrations/tmdb_match/client.py",
        "integrations/tmdb_match/search.py",
    ),
}

PHASE3_COMPLETED_CLUSTERS: tuple[str, ...] = ("runtime_config", "cloud115_cd2", "share115", "tmdb_match")

BASELINE_FILE_MAP: dict[tuple[str, str | None], str] = {
    ("phase1", None): "tools/baselines/typecheck_tg_bot_app.txt",
    ("phase2", None): "tools/baselines/typecheck_share_resolver.txt",
    ("phase3", "runtime_config"): "tools/baselines/typecheck_integrations_runtime_config.txt",
    ("phase3", "cloud115_cd2"): "tools/baselines/typecheck_integrations_cloud115_cd2.txt",
    ("phase3", "share115"): "tools/baselines/typecheck_integrations_share115.txt",
    ("phase3", "tmdb_match"): "tools/baselines/typecheck_integrations_tmdb_match.txt",
}

PYRIGHT_BASELINE_FILE_MAP: dict[tuple[str, str | None], str] = {
    ("phase2", None): "tools/baselines/pyright_share_resolver.txt",
}

LANE_PHASE_PROMOTIONS: dict[str, tuple[str, ...]] = {
    "ci": ("phase1", "phase2"),
    "ci-full": ("phase1", "phase2"),
    "nightly": ("phase1", "phase2", "phase3"),
}

ROOT = Path(__file__).resolve().parents[1]
PYRIGHT_CONFIG = ROOT / "pyrightconfig.json"
PYPROJECT = ROOT / "pyproject.toml"


def phase3_cluster_names() -> tuple[str, ...]:
    return tuple(PHASE3_CLUSTER_TARGETS)


def completed_phase3_cluster_names() -> tuple[str, ...]:
    return tuple(cluster for cluster in PHASE3_COMPLETED_CLUSTERS if cluster in PHASE3_CLUSTER_TARGETS)


def promoted_phase3_clusters(lane: str) -> tuple[str, ...]:
    if "phase3" in LANE_PHASE_PROMOTIONS.get(lane, ()):
        return completed_phase3_cluster_names()
    return ()


def phase3_paths(cluster: str) -> tuple[str, ...]:
    try:
        return PHASE3_CLUSTER_TARGETS[cluster]
    except KeyError as exc:
        raise ValueError(f"未知 phase3 cluster: {cluster}") from exc


def _require_cluster(phase: str, cluster: str | None) -> str | None:
    if phase == "phase3":
        if not cluster:
            raise ValueError("phase3 必须显式提供 --cluster")
        if cluster not in PHASE3_CLUSTER_TARGETS:
            raise ValueError(f"未知 phase3 cluster: {cluster}")
        return cluster
    if cluster is not None:
        raise ValueError(f"{phase} 不允许传入 cluster")
    return None


def scope_for(phase: str, *, cluster: str | None = None) -> tuple[str, ...]:
    cluster = _require_cluster(phase, cluster)
    if phase in TYPECHECK_STRICT_TARGETS:
        return TYPECHECK_STRICT_TARGETS[phase]
    if phase == "phase3" and cluster is not None:
        return phase3_paths(cluster)
    raise ValueError(f"未知 phase: {phase}")


def pyright_paths(phase: str, *, cluster: str | None = None) -> tuple[str, ...]:
    return scope_for(phase, cluster=cluster)


def mypy_paths(phase: str, *, cluster: str | None = None) -> tuple[str, ...]:
    return scope_for(phase, cluster=cluster)


def baseline_path(phase: str, *, cluster: str | None = None) -> Path:
    cluster = _require_cluster(phase, cluster)
    try:
        return Path(BASELINE_FILE_MAP[(phase, cluster)])
    except KeyError as exc:
        raise ValueError(f"未声明 baseline 路径: phase={phase!r}, cluster={cluster!r}") from exc


def pyright_baseline_path(phase: str, *, cluster: str | None = None) -> Path:
    cluster = _require_cluster(phase, cluster)
    try:
        return Path(PYRIGHT_BASELINE_FILE_MAP[(phase, cluster)])
    except KeyError as exc:
        raise ValueError(f"未声明 pyright baseline 路径: phase={phase!r}, cluster={cluster!r}") from exc


def build_pyright_plan(phase: str, *, cluster: str | None = None) -> dict[str, Any]:
    config = json.loads(PYRIGHT_CONFIG.read_text(encoding="utf-8"))
    config["typeCheckingMode"] = "strict"
    config["include"] = list(pyright_paths(phase, cluster=cluster))
    config["scope_only"] = True
    config["paths"] = list(pyright_paths(phase, cluster=cluster))
    return config


def build_mypy_command(phase: str, *, cluster: str | None = None, python_executable: str | None = None) -> list[str]:
    command = [
        python_executable or sys.executable,
        "-m",
        "mypy",
        "--config-file",
        str(PYPROJECT),
        "--follow-imports=silent",
        "--show-error-codes",
        "--hide-error-context",
        "--no-error-summary",
        "--no-pretty",
    ]
    command.extend(mypy_paths(phase, cluster=cluster))
    return command


def snapshot_payload(
    phase: str,
    diagnostics: Sequence[dict[str, Any]],
    *,
    cluster: str | None = None,
) -> dict[str, Any]:
    fingerprints = [{"path": path, "code": code, "message": message} for path, code, message in _normalize_diagnostics(diagnostics)]
    return {
        "phase": phase,
        "cluster": _require_cluster(phase, cluster),
        "scope": list(scope_for(phase, cluster=cluster)),
        "fingerprints": fingerprints,
    }


def compare_against_baseline(
    *,
    baseline_payload: dict[str, Any],
    current_payload: dict[str, Any],
    include_message: bool = True,
) -> dict[str, list[dict[str, str]]]:
    baseline = _fingerprint_map(baseline_payload.get("fingerprints", []), include_message=include_message)
    current = _fingerprint_map(current_payload.get("fingerprints", []), include_message=include_message)
    added = set(current) - set(baseline)
    removed = set(baseline) - set(current)
    return {
        "added": [current[item] for item in sorted(added)],
        "removed": [baseline[item] for item in sorted(removed)],
    }


def _normalize_path(path: str) -> str:
    normalized = Path(path).as_posix()
    if normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _normalize_diagnostics(diagnostics: Sequence[dict[str, Any]]) -> list[tuple[str, str, str]]:
    fingerprints = {
        (
            _normalize_path(str(item["path"])),
            str(item.get("code") or ""),
            str(item.get("message") or ""),
        )
        for item in diagnostics
    }
    return sorted(fingerprints)


def _fingerprint_set(fingerprints: Sequence[dict[str, Any]]) -> set[tuple[str, str, str]]:
    return {
        (
            _normalize_path(str(item["path"])),
            str(item.get("code") or ""),
            str(item.get("message") or ""),
        )
        for item in fingerprints
    }


def _fingerprint_map(fingerprints: Sequence[dict[str, Any]], *, include_message: bool) -> dict[tuple[str, ...], dict[str, str]]:
    result: dict[tuple[str, ...], dict[str, str]] = {}
    for path, code, message in sorted(_fingerprint_set(fingerprints)):
        key = (path, code, message) if include_message else (path, code)
        result.setdefault(key, {"path": path, "code": code, "message": message})
    return result


def _paths_to_prefixes(paths: Sequence[str]) -> tuple[str, ...]:
    prefixes = []
    for path in paths:
        normalized = _normalize_path(path)
        if normalized.endswith(".py"):
            prefixes.append(normalized)
        else:
            prefixes.append(f"{normalized}/")
    return tuple(prefixes)


def _is_in_scope(path: str, *, scope: Sequence[str]) -> bool:
    normalized = _normalize_path(path)
    for prefix in _paths_to_prefixes(scope):
        if prefix.endswith(".py"):
            if normalized == prefix:
                return True
            continue
        if normalized.startswith(prefix):
            return True
    return False


def _run_subprocess(command: Sequence[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command),
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _parse_mypy_output(stdout: str, stderr: str, *, scope: Sequence[str]) -> list[dict[str, str]]:
    diagnostics: list[dict[str, str]] = []
    for raw_line in (stdout + "\n" + stderr).splitlines():
        line = raw_line.strip()
        if not line or ": error:" not in line:
            continue
        if not line.startswith("/"):
            parts = line.split(":", 3)
            if len(parts) < 4:
                continue
            raw_path = parts[0]
            remainder = parts[3].strip()
        else:
            parts = line.split(":", 3)
            if len(parts) < 4:
                continue
            raw_path = parts[0]
            remainder = parts[3].strip()
        path = _normalize_path(raw_path)
        if not _is_in_scope(path, scope=scope):
            continue
        code = ""
        message = remainder
        if remainder.endswith("]") and "  [" in remainder:
            message, code_part = remainder.rsplit("  [", 1)
            code = code_part[:-1]
        diagnostics.append({"path": path, "code": code, "message": message})
    return diagnostics


def _parse_pyright_output(payload: dict[str, Any], *, scope: Sequence[str]) -> list[dict[str, str]]:
    diagnostics: list[dict[str, str]] = []
    for item in payload.get("generalDiagnostics", []):
        raw_path = item.get("file")
        if not raw_path:
            continue
        path = _normalize_path(str(raw_path))
        if path.startswith(str(ROOT.as_posix()) + "/"):
            path = path[len(ROOT.as_posix()) + 1 :]
        if not _is_in_scope(path, scope=scope):
            continue
        diagnostics.append(
            {
                "path": path,
                "code": str(item.get("rule") or ""),
                "message": str(item.get("message") or ""),
            }
        )
    return diagnostics


def _mypy_payload(phase: str, *, cluster: str | None = None) -> tuple[dict[str, Any], int]:
    scope = mypy_paths(phase, cluster=cluster)
    result = _run_subprocess(build_mypy_command(phase, cluster=cluster))
    diagnostics = _parse_mypy_output(result.stdout, result.stderr, scope=scope)
    payload = {
        "phase": phase,
        "cluster": _require_cluster(phase, cluster),
        "scope": list(scope),
        "reported_paths": sorted({item["path"] for item in diagnostics}),
        "diagnostics": snapshot_payload(phase, diagnostics, cluster=cluster)["fingerprints"],
    }
    exit_code = 1 if diagnostics else 0
    if result.returncode not in (0, 1) and not diagnostics:
        exit_code = result.returncode
    return payload, exit_code


def _pyright_payload(phase: str, *, cluster: str | None = None) -> tuple[dict[str, Any], int]:
    plan = build_pyright_plan(phase, cluster=cluster)
    runner_plan = dict(plan)
    runner_plan.pop("scope_only", None)
    with NamedTemporaryFile("w", encoding="utf-8", suffix=".json", prefix=".pyright-targets-", dir=ROOT, delete=False) as handle:
        json.dump(runner_plan, handle, ensure_ascii=False, indent=2)
        handle.flush()
        plan_path = Path(handle.name)
    try:
        command = [
            "npx",
            "pyright",
            "--outputjson",
            "--project",
            str(plan_path),
        ]
        result = _run_subprocess(command)
    finally:
        plan_path.unlink(missing_ok=True)
    payload_json = json.loads(result.stdout or "{}")
    diagnostics = _parse_pyright_output(payload_json, scope=pyright_paths(phase, cluster=cluster))
    payload = {
        "phase": phase,
        "cluster": _require_cluster(phase, cluster),
        "scope": list(pyright_paths(phase, cluster=cluster)),
        "reported_paths": sorted({item["path"] for item in diagnostics}),
        "diagnostics": snapshot_payload(phase, diagnostics, cluster=cluster)["fingerprints"],
        "summary": payload_json.get("summary", {}),
        "plan": {"paths": plan["paths"], "typeCheckingMode": plan["typeCheckingMode"], "scope_only": plan["scope_only"]},
    }
    exit_code = 1 if diagnostics else 0
    if result.returncode not in (0, 1) and not diagnostics:
        exit_code = result.returncode
    return payload, exit_code


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def emit_targets(phase: str, *, cluster: str | None = None) -> dict[str, Any]:
    payload = {
        "phase": phase,
        "cluster": _require_cluster(phase, cluster),
        "mypy_paths": list(mypy_paths(phase, cluster=cluster)),
        "pyright_paths": list(pyright_paths(phase, cluster=cluster)),
        "baseline_path": str(baseline_path(phase, cluster=cluster)),
        "pyright_baseline_path": str(pyright_baseline_path(phase, cluster=cluster)),
        "pyright_plan": build_pyright_plan(phase, cluster=cluster),
    }
    return payload


def check_baseline(phase: str, *, cluster: str | None = None) -> tuple[dict[str, Any], int]:
    baseline = json.loads(baseline_path(phase, cluster=cluster).read_text(encoding="utf-8"))
    current, exit_code = _mypy_payload(phase, cluster=cluster)
    current_snapshot = snapshot_payload(phase, current["diagnostics"], cluster=cluster)
    diff = compare_against_baseline(baseline_payload=baseline, current_payload=current_snapshot)
    payload = {
        "phase": phase,
        "cluster": _require_cluster(phase, cluster),
        "baseline_path": str(baseline_path(phase, cluster=cluster)),
        "scope": current_snapshot["scope"],
        "diff": diff,
    }
    if diff["added"]:
        return payload, 1
    return payload, 0 if exit_code in (0, 1) else exit_code


def _load_pyright_baseline(phase: str, cluster: str | None = None) -> dict[str, Any]:
    return json.loads(pyright_baseline_path(phase, cluster=cluster).read_text(encoding="utf-8"))


def check_pyright_baseline(phase: str, *, cluster: str | None = None) -> tuple[dict[str, Any], int]:
    baseline = _load_pyright_baseline(phase, cluster=cluster)
    current, exit_code = _pyright_payload(phase, cluster=cluster)
    current_snapshot = snapshot_payload(phase, current["diagnostics"], cluster=cluster)
    diff = compare_against_baseline(baseline_payload=baseline, current_payload=current_snapshot, include_message=False)
    payload = {
        "phase": phase,
        "cluster": _require_cluster(phase, cluster),
        "baseline_path": str(pyright_baseline_path(phase, cluster=cluster)),
        "scope": current_snapshot["scope"],
        "diff": diff,
        "summary": current.get("summary", {}),
    }
    if diff["added"]:
        return payload, 1
    return payload, 0 if exit_code in (0, 1) else exit_code


def snapshot_pyright_baseline(phase: str, *, cluster: str | None = None) -> dict[str, Any]:
    current, _ = _pyright_payload(phase, cluster=cluster)
    payload = snapshot_payload(phase, current["diagnostics"], cluster=cluster)
    path = pyright_baseline_path(phase, cluster=cluster)
    _write_json(path, payload)
    return payload


def snapshot_baseline(phase: str, *, cluster: str | None = None) -> dict[str, Any]:
    current, _ = _mypy_payload(phase, cluster=cluster)
    payload = snapshot_payload(phase, current["diagnostics"], cluster=cluster)
    path = baseline_path(phase, cluster=cluster)
    _write_json(path, payload)
    return payload


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))


def _parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="共享类型检查 runner。")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_phase_parser(name: str) -> argparse.ArgumentParser:
        subparser = subparsers.add_parser(name)
        subparser.add_argument("phase")
        subparser.add_argument("--cluster")
        subparser.add_argument("--report-json", action="store_true")
        return subparser

    add_phase_parser("emit-targets")
    add_phase_parser("run-mypy")
    add_phase_parser("run-pyright")
    add_phase_parser("check-baseline")
    add_phase_parser("snapshot-baseline")
    add_phase_parser("check-pyright-baseline")
    add_phase_parser("snapshot-pyright-baseline")

    promoted_phase_parser = subparsers.add_parser("emit-promoted-phase3-clusters")
    promoted_phase_parser.add_argument("lane")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv or sys.argv[1:])
    if args.command == "emit-targets":
        _print_json(emit_targets(args.phase, cluster=args.cluster))
        return 0
    if args.command == "run-mypy":
        payload, exit_code = _mypy_payload(args.phase, cluster=args.cluster)
        if args.report_json:
            _print_json(payload)
        else:
            _print_json(payload)
        return exit_code
    if args.command == "run-pyright":
        payload, exit_code = _pyright_payload(args.phase, cluster=args.cluster)
        if args.report_json:
            _print_json(payload)
        else:
            _print_json(payload)
        return exit_code
    if args.command == "emit-promoted-phase3-clusters":
        for cluster in promoted_phase3_clusters(args.lane):
            print(cluster)
        return 0
    if args.command == "check-baseline":
        payload, exit_code = check_baseline(args.phase, cluster=args.cluster)
        _print_json(payload)
        return exit_code
    if args.command == "check-pyright-baseline":
        payload, exit_code = check_pyright_baseline(args.phase, cluster=args.cluster)
        _print_json(payload)
        return exit_code
    if args.command == "snapshot-baseline":
        payload = snapshot_baseline(args.phase, cluster=args.cluster)
        _print_json(payload)
        return 0
    if args.command == "snapshot-pyright-baseline":
        payload = snapshot_pyright_baseline(args.phase, cluster=args.cluster)
        _print_json(payload)
        return 0
    raise AssertionError(f"未知命令: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
