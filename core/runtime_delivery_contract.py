from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.data_paths import data_fallback_health_warnings
from core.roles import get_app_role
from settings.runtime import get_settings_load_errors, in_safe_mode

REQUIRED_RUNTIME_ROUTE_PATHS = frozenset(
    {
        "/health",
        "/livez",
        "/readyz",
        "/startupz",
    }
)
OPTIONAL_RUNTIME_ROUTE_PATHS = frozenset({"/metrics"})
ROLE_INIT_HOOKS = frozenset({"core_context: wire", "services: register", "services: start"})
REASON_CODES = frozenset(
    {
        "startup_incomplete",
        "bootstrap_failed",
        "dependency_unavailable",
        "api_surface_unavailable",
        "worker_loop_unavailable",
        "optional_capability_degraded",
        "fail_open_active",
        "suppressed_exception",
        "metrics_unavailable",
    }
)


@dataclass(frozen=True)
class ProbeResult:
    status_code: int
    data: dict[str, Any]


@dataclass(frozen=True)
class RuntimeDeliveryContract:
    livez: ProbeResult
    readyz: ProbeResult
    startupz: ProbeResult


def evaluate_runtime_delivery_contract(app: Any) -> RuntimeDeliveryContract:
    role = get_app_role()
    startup_report = _coerce_report(getattr(app.state, "startup_report", None))
    warnings = _collect_runtime_warnings(app)
    route_paths = _collect_accessible_route_paths(app=app, role=role)

    return RuntimeDeliveryContract(
        livez=_build_livez(role=role, startup_report=startup_report),
        readyz=_build_readyz(app=app, role=role, startup_report=startup_report, warnings=warnings, route_paths=route_paths),
        startupz=_build_startupz(role=role, startup_report=startup_report),
    )


def _coerce_report(report: Any) -> dict[str, Any]:
    if isinstance(report, dict):
        return dict(report)
    return {}


def _collect_route_paths(app: Any) -> set[str]:
    paths: set[str] = set()
    for route in getattr(app, "routes", []) or []:
        path = str(getattr(route, "path", "") or "").strip()
        if path:
            paths.add(path)
    return paths


def _collect_accessible_route_paths(*, app: Any, role: str) -> set[str]:
    paths = _collect_route_paths(app)
    if role != "all":
        paths -= {"/livez", "/readyz", "/startupz"}
    return paths


def _collect_runtime_warnings(app: Any) -> list[str]:
    warnings = list(getattr(app.state, "health_warnings", []) or [])
    for item in get_settings_load_errors() or []:
        warnings.append(f"config_error: {item}")
    if in_safe_mode():
        warnings.append("safe_mode: rescue_mode_enabled")
    warnings.extend(_collect_optional_service_reasons(app))
    warnings.extend(_collect_degraded_hook_reasons(_coerce_report(getattr(app.state, "startup_report", None))))
    warnings.extend(data_fallback_health_warnings())
    return _dedupe_strings(warnings)


def _collect_optional_service_reasons(app: Any) -> list[str]:
    manager = getattr(app.state, "service_manager", None)
    services = getattr(manager, "services", []) or []
    names = {str(getattr(service, "name", type(service).__name__) or "").strip() for service in services}
    reasons: list[str] = []

    if "dashboard_health" in names and getattr(app.state, "dashboard_health", None) is None:
        reasons.append("optional_service_degraded: dashboard_health")
    if "crawler" in names and getattr(app.state, "crawler_db_pool", None) is None:
        reasons.append("optional_service_degraded: crawler")
    if "cloud115_cookie_health" in names and getattr(app.state, "cloud115_health_state", None) is None:
        reasons.append("optional_service_degraded: cloud115_cookie_health")

    return reasons


def _collect_degraded_hook_reasons(startup_report: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    for item in startup_report.get("hooks", []) or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("status", "") or "").strip().lower() != "degraded":
            continue
        name = str(item.get("name", "") or "").strip() or "unknown"
        reasons.append(f"startup_hook_degraded: {name}")
    return reasons


def _build_livez(*, role: str, startup_report: dict[str, Any]) -> ProbeResult:
    failed_reasons = _startup_failed_reasons(startup_report)
    if failed_reasons:
        return ProbeResult(
            status_code=503,
            data={
                "role": role,
                "status": "failed",
                "reasons": failed_reasons,
            },
        )

    return ProbeResult(
        status_code=200,
        data={
            "role": role,
            "status": "ok",
        },
    )


def _build_readyz(
    *,
    app: Any,
    role: str,
    startup_report: dict[str, Any],
    warnings: list[str],
    route_paths: set[str],
) -> ProbeResult:
    failed_reasons = _startup_failed_reasons(startup_report)
    contextual_failed_reasons, degraded_reasons = _split_warning_reasons(warnings)
    degraded_reasons = _dedupe_reasons([*degraded_reasons, *_collect_optional_observability_reasons(route_paths)])
    not_ready_reasons = _collect_not_ready_reasons(app=app, startup_report=startup_report, route_paths=route_paths)

    if failed_reasons:
        reasons = _dedupe_reasons([*failed_reasons, *contextual_failed_reasons])
        return ProbeResult(
            status_code=503,
            data={
                "degraded": False,
                "role": role,
                "status": "failed",
                "reasons": reasons,
            },
        )

    if not_ready_reasons:
        return ProbeResult(
            status_code=503,
            data={
                "degraded": False,
                "role": role,
                "status": "not_ready",
                "reasons": _dedupe_reasons(not_ready_reasons),
            },
        )

    if degraded_reasons:
        return ProbeResult(
            status_code=200,
            data={
                "degraded": True,
                "role": role,
                "status": "degraded",
                "reasons": _dedupe_reasons(degraded_reasons),
            },
        )

    return ProbeResult(
        status_code=200,
        data={
            "degraded": False,
            "role": role,
            "status": "ok",
        },
    )


def _build_startupz(*, role: str, startup_report: dict[str, Any]) -> ProbeResult:
    phase = _infer_startup_phase(startup_report)
    failed_reasons = _startup_failed_reasons(startup_report)

    if failed_reasons:
        return ProbeResult(
            status_code=503,
            data={
                "role": role,
                "status": "failed",
                "phase": phase,
                "reasons": failed_reasons,
            },
        )

    if str(startup_report.get("ready_at", "") or "").strip():
        return ProbeResult(
            status_code=200,
            data={
                "role": role,
                "status": "ok",
                "phase": "steady",
            },
        )

    return ProbeResult(
        status_code=503,
        data={
            "role": role,
            "status": "starting",
            "phase": phase,
            "reasons": ["startup_incomplete"],
        },
    )


def _startup_failed_reasons(startup_report: dict[str, Any]) -> list[str]:
    failed_critical = str(startup_report.get("failed_critical", "") or "").strip()
    if failed_critical:
        return ["bootstrap_failed"]

    for item in startup_report.get("hooks", []) or []:
        if not isinstance(item, dict):
            continue
        if not bool(item.get("critical")):
            continue
        if str(item.get("status", "") or "").strip().lower() == "fail":
            return ["bootstrap_failed"]

    if startup_report and startup_report.get("ok") is False:
        return ["bootstrap_failed"]

    return []


def _split_warning_reasons(warnings: list[str]) -> tuple[list[str], list[str]]:
    contextual_failed: list[str] = []
    degraded: list[str] = []

    for reason in warnings:
        text = str(reason or "").strip()
        if not text:
            continue
        if text.startswith("metrics_") or text.startswith("metrics:"):
            degraded.append("metrics_unavailable")
            continue
        if "suppressed_exception" in text:
            contextual_failed.append("suppressed_exception")
            continue
        if text.startswith("optional_service_degraded:") or text.startswith("startup_hook_degraded:"):
            degraded.append("optional_capability_degraded")
            continue
        if text.startswith("config_error:") or text.startswith("safe_mode:") or text.startswith("storage_"):
            contextual_failed.append("fail_open_active")
            continue
        if text == "cloud115_cookie_missing":
            degraded.append("optional_capability_degraded")
            continue
        contextual_failed.append("fail_open_active")

    return _dedupe_reasons(contextual_failed), _dedupe_reasons(degraded)


def _collect_not_ready_reasons(*, app: Any, startup_report: dict[str, Any], route_paths: set[str]) -> list[str]:
    reasons: list[str] = []
    if not str(startup_report.get("ready_at", "") or "").strip():
        reasons.append("dependency_unavailable")

    missing_routes = sorted(REQUIRED_RUNTIME_ROUTE_PATHS - route_paths)
    if missing_routes:
        reasons.append("api_surface_unavailable")

    worker = getattr(app.state, "notifier_worker", None)
    if worker is None:
        reasons.append("worker_loop_unavailable")
    else:
        running_workers = getattr(worker, "running_workers", 0)
        try:
            worker_count = int(running_workers or 0)
        except (TypeError, ValueError):
            worker_count = 0
            reasons.append("worker_loop_unavailable")
        if worker_count <= 0:
            reasons.append("worker_loop_unavailable")
        if not hasattr(worker, "queue_size") or not hasattr(worker, "max_queue_size"):
            reasons.append("worker_loop_unavailable")

    ctx = getattr(app.state, "ctx", None)
    if ctx is None:
        reasons.append("worker_loop_unavailable")
    elif getattr(ctx, "notifier_worker", None) is None:
        reasons.append("worker_loop_unavailable")

    return _dedupe_reasons(reasons)


def _collect_optional_observability_reasons(route_paths: set[str]) -> list[str]:
    missing_optional_routes = OPTIONAL_RUNTIME_ROUTE_PATHS - route_paths
    if missing_optional_routes:
        return ["metrics_unavailable"]
    return []


def _infer_startup_phase(startup_report: dict[str, Any]) -> str:
    if str(startup_report.get("ready_at", "") or "").strip():
        return "steady"

    hooks = startup_report.get("hooks", []) or []
    saw_any_hook = False
    saw_role_hook = False
    for item in hooks:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status", "") or "").strip().lower()
        if status not in {"ok", "degraded", "fail"}:
            continue
        saw_any_hook = True
        if str(item.get("name", "") or "").strip() in ROLE_INIT_HOOKS:
            saw_role_hook = True

    if saw_role_hook:
        return "role_init"
    if saw_any_hook or str(startup_report.get("started_at", "") or "").strip():
        return "dependency_init"
    return "bootstrap"


def _dedupe_reasons(items: list[Any]) -> list[str]:
    out = _dedupe_strings(items)
    return [text for text in out if text in REASON_CODES]


def _dedupe_strings(items: list[Any]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out
