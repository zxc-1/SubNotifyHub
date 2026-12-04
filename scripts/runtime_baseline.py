#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_COMPOSE_FILE = PROJECT_ROOT / "docker-compose.yaml"
BASELINE_PREFIX = "runtime-single-container-all-"
BASELINE_FILE_RE = re.compile(r"^runtime-single-container-all-\d{8}T\d{6}Z\.json$")
DEFAULT_SERVICE_NAME = "subnotifyhub"
DEFAULT_HOST_PORT = 8001
DEFAULT_BASE_URL = f"http://127.0.0.1:{DEFAULT_HOST_PORT}"
DEFAULT_HTTP_TIMEOUT_SEC = 5.0
DEFAULT_PROBE_TIMEOUT_SEC = 120.0
DEFAULT_RESTART_TIMEOUT_SEC = 120.0
RUNTIME_ENV_OVERRIDES = {
    "APP_ROLE": "all",
    "TZ": "Asia/Shanghai",
    "NOTIFIER_DRY_RUN": "1",
    "FORWARD_BRIDGE_ENABLED": "0",
    "CRAWLER_ENABLED": "0",
    "LOG_LEVEL": "ERROR",
    "BIZ_DETAIL": "0",
}
REQUIRED_ENDPOINTS = ("/startupz", "/readyz", "/livez", "/health")
OPTIONAL_ENDPOINTS = ("/metrics",)
RuntimeBaselineInit = tuple[
    str,
    list[dict[str, Any]],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
]


class BaselineFailure(RuntimeError):
    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage
        self.message = message


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def compact_text(text: str, limit: int = 4000) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return f"{value[:limit]}...(truncated)"


def default_report_path() -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return PROJECT_ROOT / "data" / "baseline" / f"{BASELINE_PREFIX}{stamp}.json"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="为 single-container + APP_ROLE=all 生成 runtime baseline 报告。")
    parser.add_argument(
        "--report-file",
        default="",
        help=f"输出 JSON 文件路径；若显式指定，文件名也必须是 {BASELINE_PREFIX}<timestamp>.json",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"运行时 HTTP 基地址，默认：{DEFAULT_BASE_URL}",
    )
    parser.add_argument(
        "--service",
        default=DEFAULT_SERVICE_NAME,
        help=f"docker compose restart 使用的服务名，默认：{DEFAULT_SERVICE_NAME}",
    )
    parser.add_argument(
        "--probe-timeout-sec",
        type=float,
        default=DEFAULT_PROBE_TIMEOUT_SEC,
        help="单次启动后的 probe 收敛等待时间（秒）。",
    )
    parser.add_argument(
        "--restart-timeout-sec",
        type=float,
        default=DEFAULT_RESTART_TIMEOUT_SEC,
        help="restart 后的 probe 恢复等待时间（秒）。",
    )
    parser.add_argument(
        "--http-timeout-sec",
        type=float,
        default=DEFAULT_HTTP_TIMEOUT_SEC,
        help="单次 HTTP 请求超时（秒）。",
    )
    return parser


def _port_from_base_url(base_url: str) -> int:
    parsed = urlsplit(base_url)
    if parsed.port is None:
        raise BaselineFailure("validate_base_url", f"base-url 必须包含端口，实际收到：{base_url!r}")
    return int(parsed.port)


def _base_url_with_port(base_url: str, port: int) -> str:
    parsed = urlsplit(base_url)
    host = parsed.hostname or "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{int(port)}"
    return urlunsplit((parsed.scheme or "http", netloc, parsed.path.rstrip("/"), parsed.query, parsed.fragment)).rstrip("/")


def _can_bind_host_port(port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("0.0.0.0", int(port)))
            return True
    except OSError:
        return False


def _pick_runtime_host_port(preferred: int) -> int:
    if _can_bind_host_port(preferred):
        return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("0.0.0.0", 0))
        return int(sock.getsockname()[1])


def _rewrite_runtime_ports(ports: list[Any], *, host_port: int) -> list[Any]:
    rewritten: list[Any] = []
    replaced = False
    for entry in ports:
        if isinstance(entry, str) and entry.endswith(":8000"):
            rewritten.append(f"{int(host_port)}:8000")
            replaced = True
            continue
        rewritten.append(entry)
    if not replaced:
        rewritten.append(f"{int(host_port)}:8000")
    return rewritten


def resolve_report_path(raw: str) -> Path:
    if raw.strip():
        path = Path(raw.strip()).expanduser().resolve()
        if not BASELINE_FILE_RE.match(path.name):
            raise BaselineFailure(
                "validate_report_path",
                f"runtime baseline 产物文件名必须固定为 {BASELINE_PREFIX}<timestamp>.json，实际收到：{path.name}",
            )
        return path
    return default_report_path()


def build_runtime_compose(project_name: str, *, host_port: int = DEFAULT_HOST_PORT) -> tuple[Path, dict[str, Any]]:
    compose = yaml.safe_load(SOURCE_COMPOSE_FILE.read_text(encoding="utf-8"))
    services = compose.get("services") or {}
    service = dict(services.get(DEFAULT_SERVICE_NAME) or {})
    if not service:
        raise BaselineFailure("prepare_compose", "docker-compose.yaml 缺少 subnotifyhub 服务，无法生成 runtime baseline。")

    service.pop("container_name", None)
    environment = dict(service.get("environment") or {})
    environment.update(RUNTIME_ENV_OVERRIDES)
    service["environment"] = environment
    service["ports"] = _rewrite_runtime_ports(list(service.get("ports") or []), host_port=host_port)

    media_dir = (PROJECT_ROOT / "data" / "runtime-baseline" / "media").resolve()
    media_dir.mkdir(parents=True, exist_ok=True)

    normalized_volumes: list[Any] = []
    media_replaced = False
    for entry in list(service.get("volumes") or []):
        if isinstance(entry, str) and ":/media" in entry:
            normalized_volumes.append(f"{media_dir}:/media")
            media_replaced = True
            continue
        normalized_volumes.append(entry)
    if not media_replaced:
        normalized_volumes.append(f"{media_dir}:/media")
    service["volumes"] = normalized_volumes

    compose["services"][DEFAULT_SERVICE_NAME] = service

    with tempfile.NamedTemporaryFile(
        prefix=f"{project_name}-",
        suffix=".compose.yaml",
        delete=False,
        dir=str(PROJECT_ROOT),
    ) as handle:
        temp_path = Path(handle.name)
        handle.write(yaml.safe_dump(compose, sort_keys=False, allow_unicode=True).encode("utf-8"))

    return temp_path, {
        "source_file": str(SOURCE_COMPOSE_FILE),
        "runtime_compose_file": str(temp_path),
        "project_name": project_name,
        "service": DEFAULT_SERVICE_NAME,
        "env_overrides": dict(RUNTIME_ENV_OVERRIDES),
        "media_mount": str(media_dir),
        "host_port": int(host_port),
    }


def command_to_text(argv: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in argv)


def run_command(
    argv: list[str],
    *,
    stage: str,
    executed_commands: list[dict[str, Any]],
    cwd: Path = PROJECT_ROOT,
    capture_output: bool = True,
) -> subprocess.CompletedProcess[str]:
    started_at = utc_now()
    start_monotonic = time.monotonic()
    try:
        result = subprocess.run(
            argv,
            cwd=str(cwd),
            capture_output=capture_output,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as exc:
        duration = round(time.monotonic() - start_monotonic, 3)
        executed_commands.append(
            {
                "stage": stage,
                "argv": argv,
                "command": command_to_text(argv),
                "started_at_utc": started_at,
                "duration_sec": duration,
                "returncode": None,
                "stdout_preview": "",
                "stderr_preview": str(exc),
            }
        )
        raise BaselineFailure(stage, f"命令不可用：{argv[0]!r}，原始错误：{exc}") from exc

    duration = round(time.monotonic() - start_monotonic, 3)
    executed_commands.append(
        {
            "stage": stage,
            "argv": argv,
            "command": command_to_text(argv),
            "started_at_utc": started_at,
            "duration_sec": duration,
            "returncode": result.returncode,
            "stdout_preview": compact_text(result.stdout or ""),
            "stderr_preview": compact_text(result.stderr or ""),
        }
    )
    return result


def compose_command(compose_file: Path, project_name: str, *parts: str) -> list[str]:
    return [
        "docker",
        "compose",
        "--project-name",
        project_name,
        "-f",
        str(compose_file),
        *parts,
    ]


def build_compose_summary(config_stdout: str, metadata: dict[str, Any]) -> dict[str, Any]:
    parsed = yaml.safe_load(config_stdout) or {}
    service = (parsed.get("services") or {}).get(DEFAULT_SERVICE_NAME) or {}
    build = service.get("build") or {}
    ports = service.get("ports") or []
    environment = service.get("environment") or {}

    return {
        "ok": True,
        "summary": {
            "service": DEFAULT_SERVICE_NAME,
            "project_name": metadata["project_name"],
            "source_file": metadata["source_file"],
            "runtime_compose_file": metadata["runtime_compose_file"],
            "build_target": build.get("target"),
            "ports": ports,
            "host_port": metadata.get("host_port"),
            "app_role": environment.get("APP_ROLE"),
            "env_overrides": {key: environment.get(key) for key in RUNTIME_ENV_OVERRIDES},
            "media_mount": metadata["media_mount"],
        },
        "config_preview": compact_text(config_stdout),
    }


def fetch_http(url: str, *, timeout_sec: float) -> dict[str, Any]:
    request = Request(url, headers={"Accept": "application/json, text/plain"})
    started = time.monotonic()
    raw_body = ""
    status_code: int | None = None
    try:
        with urlopen(request, timeout=timeout_sec) as response:
            status_code = response.getcode()
            raw_body = response.read().decode("utf-8", errors="replace")
            content_type = response.headers.get("Content-Type", "")
    except HTTPError as exc:
        status_code = exc.code
        raw_body = exc.read().decode("utf-8", errors="replace")
        content_type = exc.headers.get("Content-Type", "")
    except URLError as exc:
        return {
            "url": url,
            "status_code": None,
            "elapsed_ms": round((time.monotonic() - started) * 1000.0, 2),
            "reachable": False,
            "error": str(getattr(exc, "reason", exc)),
        }
    except Exception as exc:  # pragma: no cover - 防御性兜底
        return {
            "url": url,
            "status_code": None,
            "elapsed_ms": round((time.monotonic() - started) * 1000.0, 2),
            "reachable": False,
            "error": f"{type(exc).__name__}: {exc}",
        }

    payload: Any = None
    if "json" in content_type or raw_body.lstrip().startswith("{"):
        try:
            payload = json.loads(raw_body)
        except json.JSONDecodeError:
            payload = None

    data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else None
    return {
        "url": url,
        "status_code": status_code,
        "elapsed_ms": round((time.monotonic() - started) * 1000.0, 2),
        "reachable": status_code is not None,
        "success": bool(payload.get("success")) if isinstance(payload, dict) else None,
        "probe": {
            "role": data.get("role") if data else None,
            "status": data.get("status") if data else None,
            "degraded": data.get("degraded") if data else None,
            "reasons": data.get("reasons") if data else None,
            "phase": data.get("phase") if data else None,
        }
        if data
        else None,
        "body_preview": compact_text(raw_body, limit=1500),
    }


def wait_for_endpoint(
    base_url: str,
    path: str,
    *,
    timeout_sec: float,
    http_timeout_sec: float,
    terminal_predicate,
) -> dict[str, Any]:
    deadline = time.monotonic() + max(1.0, timeout_sec)
    attempts = 0
    last_result: dict[str, Any] = {
        "url": f"{base_url}{path}",
        "status_code": None,
        "reachable": False,
        "error": "未开始轮询",
    }

    while time.monotonic() < deadline:
        attempts += 1
        current = fetch_http(f"{base_url}{path}", timeout_sec=http_timeout_sec)
        current["attempts"] = attempts
        last_result = current
        if terminal_predicate(current):
            current["terminal_state_reached"] = True
            return current
        time.sleep(1.0)

    last_result["attempts"] = attempts
    last_result["terminal_state_reached"] = False
    last_result.setdefault("error", f"{path} 在 {timeout_sec}s 内未达到终态")
    return last_result


def collect_probe_snapshot(
    base_url: str,
    *,
    settle_timeout_sec: float,
    http_timeout_sec: float,
) -> dict[str, Any]:
    snapshot: dict[str, Any] = {}
    snapshot["/startupz"] = wait_for_endpoint(
        base_url,
        "/startupz",
        timeout_sec=settle_timeout_sec,
        http_timeout_sec=http_timeout_sec,
        terminal_predicate=lambda item: (item.get("probe") or {}).get("status") in {"ok", "failed"},
    )

    for path in ("/readyz", "/livez", "/health", "/metrics"):
        snapshot[path] = wait_for_endpoint(
            base_url,
            path,
            timeout_sec=http_timeout_sec * 3,
            http_timeout_sec=http_timeout_sec,
            terminal_predicate=lambda item: item.get("status_code") is not None,
        )
    return snapshot


def _metrics_reachable(snapshot: dict[str, Any]) -> bool:
    # baseline 不带 METRICS_TOKEN，401/403 说明路由已挂出、只是被鉴权挡住。
    return (snapshot.get("/metrics") or {}).get("status_code") in {200, 401, 403}


def evaluate_snapshot(snapshot: dict[str, Any]) -> tuple[bool, list[str]]:
    failures: list[str] = []

    def probe_data(path: str) -> dict[str, Any]:
        item = snapshot.get(path) or {}
        probe = item.get("probe")
        return probe if isinstance(probe, dict) else {}

    startup = probe_data("/startupz")
    readyz = probe_data("/readyz")
    livez = probe_data("/livez")
    health = probe_data("/health")

    if snapshot.get("/startupz", {}).get("status_code") != 200 or startup.get("status") != "ok":
        failures.append("startup_not_ok")
    if snapshot.get("/readyz", {}).get("status_code") != 200 or readyz.get("status") not in {"ok", "degraded"}:
        failures.append("readyz_not_ready")
    if snapshot.get("/livez", {}).get("status_code") != 200 or livez.get("status") != "ok":
        failures.append("livez_not_ok")
    if snapshot.get("/health", {}).get("status_code") != 200 or health.get("status") not in {"ok", "degraded"}:
        failures.append("health_not_ready")

    for path in REQUIRED_ENDPOINTS:
        role = probe_data(path).get("role")
        if role != "all":
            failures.append(f"{path}_role_not_all")

    return (not failures, failures)


def build_summary(
    *,
    compose_ok: bool,
    initial_snapshot: dict[str, Any],
    restart_snapshot: dict[str, Any],
    metrics_reachable: bool,
    failure: BaselineFailure | None,
) -> dict[str, Any]:
    initial_ok, initial_failures = evaluate_snapshot(initial_snapshot) if initial_snapshot else (False, ["initial_snapshot_missing"])
    restart_ok, restart_failures = evaluate_snapshot(restart_snapshot) if restart_snapshot else (False, ["restart_snapshot_missing"])
    return {
        "passed": compose_ok and initial_ok and restart_ok and failure is None,
        "compose_ok": compose_ok,
        "initial_probe_ok": initial_ok,
        "restart_probe_ok": restart_ok,
        "metrics_reachable": metrics_reachable,
        "initial_failures": initial_failures,
        "restart_failures": restart_failures,
        "failure_stage": failure.stage if failure else None,
        "failure_message": failure.message if failure else "",
    }


def _init_runtime_baseline_report(
    report_file: Path,
) -> RuntimeBaselineInit:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    project_name = f"runtimebaseline{stamp}"
    executed_commands: list[dict[str, Any]] = []
    initial_snapshot: dict[str, Any] = {}
    restart_snapshot: dict[str, Any] = {}
    compose_summary: dict[str, Any] = {"ok": False, "summary": {}, "config_preview": ""}
    restart_recovery: dict[str, Any] = {}

    report: dict[str, Any] = {
        "generated_at_utc": utc_now(),
        "executed_commands": executed_commands,
        "posture": "single-container",
        "role": "all",
        "compose_config": compose_summary,
        "probe_results": {
            "initial": initial_snapshot,
            "post_restart": restart_snapshot,
        },
        "metrics_reachable": False,
        "restart_recovery": restart_recovery,
        "summary": {},
        "coverage": {
            "required_endpoints": list(REQUIRED_ENDPOINTS),
            "optional_endpoints": list(OPTIONAL_ENDPOINTS),
            "restart_drill": True,
            "external_dependencies_stubbed_via_compose_env": dict(RUNTIME_ENV_OVERRIDES),
            "baseline_artifact": str(report_file),
        },
    }
    return project_name, executed_commands, initial_snapshot, restart_snapshot, compose_summary, restart_recovery, report


def _execute_runtime_baseline(
    *,
    args: argparse.Namespace,
    project_name: str,
    executed_commands: list[dict[str, Any]],
    initial_snapshot: dict[str, Any],
    restart_snapshot: dict[str, Any],
    compose_summary: dict[str, Any],
    restart_recovery: dict[str, Any],
    report: dict[str, Any],
) -> tuple[Path | None, dict[str, Any], dict[str, Any]]:
    compose_file, compose_metadata = build_runtime_compose(project_name, host_port=_port_from_base_url(args.base_url))
    report["coverage"]["compose_source"] = compose_metadata["source_file"]
    report["coverage"]["runtime_compose_file"] = compose_metadata["runtime_compose_file"]

    config_result = run_command(
        compose_command(compose_file, project_name, "config"),
        stage="compose_config",
        executed_commands=executed_commands,
    )
    if config_result.returncode != 0:
        raise BaselineFailure(
            "compose_config",
            f"docker compose config 失败，stderr={compact_text(config_result.stderr, limit=500)}",
        )
    compose_summary.update(build_compose_summary(config_result.stdout, compose_metadata))
    report["compose_config"] = compose_summary

    up_result = run_command(
        compose_command(compose_file, project_name, "up", "-d", "--build"),
        stage="compose_up",
        executed_commands=executed_commands,
        capture_output=False,
    )
    if up_result.returncode != 0:
        raise BaselineFailure(
            "compose_up",
            f"docker compose up -d --build 失败，stderr={compact_text(up_result.stderr, limit=500)}",
        )

    initial_snapshot.update(
        collect_probe_snapshot(
            args.base_url,
            settle_timeout_sec=max(5.0, args.probe_timeout_sec),
            http_timeout_sec=max(1.0, args.http_timeout_sec),
        )
    )
    initial_ok, initial_failures = evaluate_snapshot(initial_snapshot)
    report["metrics_reachable"] = _metrics_reachable(initial_snapshot)
    if not initial_ok:
        raise BaselineFailure(
            "initial_probes",
            f"首次 probes 未达到 runtime baseline 要求：{', '.join(initial_failures)}",
        )

    restart_started = time.monotonic()
    restart_result = run_command(
        compose_command(compose_file, project_name, "restart", args.service),
        stage="compose_restart",
        executed_commands=executed_commands,
    )
    if restart_result.returncode != 0:
        raise BaselineFailure(
            "compose_restart",
            f"docker compose restart {args.service} 失败，stderr={compact_text(restart_result.stderr, limit=500)}",
        )

    restart_snapshot.update(
        collect_probe_snapshot(
            args.base_url,
            settle_timeout_sec=max(5.0, args.restart_timeout_sec),
            http_timeout_sec=max(1.0, args.http_timeout_sec),
        )
    )
    restart_ok, restart_failures = evaluate_snapshot(restart_snapshot)
    restart_recovery.update(
        {
            "service": args.service,
            "recovered": restart_ok,
            "recover_duration_sec": round(time.monotonic() - restart_started, 3),
            "failure_reasons": restart_failures,
        }
    )
    if not restart_ok:
        raise BaselineFailure(
            "restart_recovery",
            f"restart 后 probes 未恢复到 baseline 要求：{', '.join(restart_failures)}",
        )
    return compose_file, compose_metadata, report


def _finalize_runtime_baseline(
    *,
    report_file: Path,
    project_name: str,
    compose_file: Path | None,
    executed_commands: list[dict[str, Any]],
    compose_summary: dict[str, Any],
    initial_snapshot: dict[str, Any],
    restart_snapshot: dict[str, Any],
    report: dict[str, Any],
    failure: BaselineFailure | None,
) -> tuple[BaselineFailure | None, int]:
    exit_code = 1 if failure is not None else 0
    if compose_file is not None:
        down_result = run_command(
            compose_command(compose_file, project_name, "down", "-v"),
            stage="compose_down",
            executed_commands=executed_commands,
        )
        if down_result.returncode != 0 and failure is None:
            failure = BaselineFailure(
                "compose_down",
                f"docker compose down -v 失败，stderr={compact_text(down_result.stderr, limit=500)}",
            )
            exit_code = 1
            print(f"[runtime-baseline] FAIL stage={failure.stage}: {failure.message}", file=sys.stderr)
        try:
            compose_file.unlink(missing_ok=True)
        except OSError:
            pass

    report["compose_config"] = compose_summary
    report["summary"] = build_summary(
        compose_ok=bool(compose_summary.get("ok")),
        initial_snapshot=initial_snapshot,
        restart_snapshot=restart_snapshot,
        metrics_reachable=bool(report["metrics_reachable"]),
        failure=failure,
    )
    if failure is not None:
        report["failure"] = {"stage": failure.stage, "message": failure.message}

    report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return failure, exit_code


def main() -> int:
    args = build_parser().parse_args()
    if args.base_url == DEFAULT_BASE_URL:
        host_port = _pick_runtime_host_port(DEFAULT_HOST_PORT)
        args.base_url = _base_url_with_port(DEFAULT_BASE_URL, host_port)
    try:
        report_file = resolve_report_path(args.report_file)
    except BaselineFailure as exc:
        print(f"[runtime-baseline] FAIL stage={exc.stage}: {exc.message}", file=sys.stderr)
        return 1
    report_file.parent.mkdir(parents=True, exist_ok=True)

    (
        project_name,
        executed_commands,
        initial_snapshot,
        restart_snapshot,
        compose_summary,
        restart_recovery,
        report,
    ) = _init_runtime_baseline_report(report_file)
    failure: BaselineFailure | None = None
    compose_file: Path | None = None

    try:
        compose_file, _compose_metadata, report = _execute_runtime_baseline(
            args=args,
            project_name=project_name,
            executed_commands=executed_commands,
            initial_snapshot=initial_snapshot,
            restart_snapshot=restart_snapshot,
            compose_summary=compose_summary,
            restart_recovery=restart_recovery,
            report=report,
        )
    except BaselineFailure as exc:
        failure = exc
        print(f"[runtime-baseline] FAIL stage={exc.stage}: {exc.message}", file=sys.stderr)

    failure, exit_code = _finalize_runtime_baseline(
        report_file=report_file,
        project_name=project_name,
        compose_file=compose_file,
        executed_commands=executed_commands,
        compose_summary=compose_summary,
        initial_snapshot=initial_snapshot,
        restart_snapshot=restart_snapshot,
        report=report,
        failure=failure,
    )

    if exit_code == 0:
        print(f"[runtime-baseline] report: {report_file}")
        print(
            "[runtime-baseline] passed={passed} metrics={metrics} restart_recovered={restart}".format(
                passed=report["summary"]["passed"],
                metrics=report["metrics_reachable"],
                restart=restart_recovery.get("recovered", False),
            )
        )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
