from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core.bootstrap import create_app
from settings.runtime import reload_settings, set_settings
from tests.helpers.testclient_sessions import StartupCtxTestClient

FORMAL_PROBE_PATHS = ["/livez", "/readyz", "/startupz"]
FORMAL_PROBE_ALLOWED_STATUSES = {
    "/livez": {"ok", "failed"},
    "/readyz": {"ok", "degraded", "not_ready", "failed"},
    "/startupz": {"starting", "ok", "failed"},
}
FORMAL_PROBE_ALLOWED_REASON_CODES = {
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
STARTUP_ALLOWED_PHASES = {"bootstrap", "dependency_init", "role_init", "steady"}
COMPAT_PROBE_ALLOWED_STATUSES = {
    "/health": {200, 503},
    "/metrics": {200},
}
COMPAT_PROBE_PATHS = list(COMPAT_PROBE_ALLOWED_STATUSES)


# /metrics 需要 METRICS_TOKEN；探针合同按「运维已配置 token」的姿势访问，未配置时的 403 单独断言。
_METRICS_TOKEN = "probe-contract-metrics-token"


def _make_client(monkeypatch: pytest.MonkeyPatch, role: str, *, metrics_token: str | None = _METRICS_TOKEN) -> TestClient:
    monkeypatch.setenv("APP_ROLE", role)
    if metrics_token is None:
        monkeypatch.delenv("METRICS_TOKEN", raising=False)
    else:
        monkeypatch.setenv("METRICS_TOKEN", metrics_token)
    set_settings(None)
    reload_settings()
    app = create_app()
    headers = {"Authorization": f"Bearer {metrics_token}"} if metrics_token else None
    return StartupCtxTestClient(app, raise_server_exceptions=False, headers=headers)


def _make_single_container_all_client(monkeypatch: pytest.MonkeyPatch, **kwargs) -> TestClient:
    return _make_client(monkeypatch, "all", **kwargs)


def _make_api_only_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    return _make_client(monkeypatch, "api")


def _collect_compat_probe_failures(statuses: dict[str, int]) -> dict[str, int]:
    return {path: status for path, status in statuses.items() if path in COMPAT_PROBE_ALLOWED_STATUSES and status not in COMPAT_PROBE_ALLOWED_STATUSES[path]}


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_reasons(payload: dict[str, object]) -> list[str]:
    reasons = payload.get("reasons")
    if reasons is None:
        return []
    assert isinstance(reasons, list), f"reasons 必须是列表: {reasons!r}"
    assert all(isinstance(item, str) and item.strip() for item in reasons), f"reasons 必须是非空字符串列表: {reasons!r}"
    assert all(reason in FORMAL_PROBE_ALLOWED_REASON_CODES for reason in reasons), f"正式 probes 的 reasons 只能是稳定 machine codes，实际收到: {reasons!r}"
    return reasons


def _extract_success_payload(response) -> dict[str, object]:
    body = response.json()
    assert body["success"] is True, f"probe 必须返回 success envelope: {body!r}"
    data = body["data"]
    assert isinstance(data, dict), f"probe.data 必须是对象: {body!r}"
    return data


def _assert_formal_probe_contract(path: str, response) -> dict[str, object]:
    assert response.status_code in {200, 503}, f"{path} HTTP status 非法: {response.status_code}, body={response.text}"
    payload = _extract_success_payload(response)
    assert payload["role"] == "all", f"{path} 在单容器正式姿势下 data.role 必须固定为 all: {payload!r}"
    status = payload["status"]
    assert status in FORMAL_PROBE_ALLOWED_STATUSES[path], f"{path} data.status 不在正式合同枚举里: {status!r}, payload={payload!r}"
    reasons = _normalize_reasons(payload)
    if status != "ok":
        assert reasons, f"{path} 非 ok 状态必须携带 reasons: {payload!r}"
    if path == "/readyz":
        assert payload.get("degraded") is (status == "degraded"), "/readyz.degraded 必须严格等于 readyz.status == 'degraded'"
    if path == "/startupz":
        phase = payload.get("phase")
        assert phase in STARTUP_ALLOWED_PHASES, f"/startupz.data.phase 不在正式合同枚举里: {phase!r}, payload={payload!r}"
        if status == "ok":
            assert phase == "steady", f"/startupz 进入 ok 后 phase 必须是 steady: {payload!r}"
    return payload


def _assert_health_aligns_with_readyz(health_response, ready_response) -> tuple[dict[str, object], dict[str, object]]:
    ready_payload = _assert_formal_probe_contract("/readyz", ready_response)
    health_payload = _extract_success_payload(health_response)

    assert health_response.status_code == ready_response.status_code, "/health 的 HTTP status 必须与 /readyz 同级，不能更宽松"
    assert health_payload["role"] == ready_payload["role"] == "all"
    assert health_payload["status"] == ready_payload["status"], "/health 必须复用 shared readiness contract，不允许另起炉灶"
    assert _normalize_reasons(health_payload) == _normalize_reasons(ready_payload), "/health 的 reasons 必须与 /readyz 对齐"
    assert health_payload["degraded"] is (ready_payload["status"] == "degraded"), "/health.degraded 必须严格等于 readyz.status == 'degraded'"
    return health_payload, ready_payload


def _stamp_all_role_ready_state(app) -> None:
    app.state.startup_report = {
        "ok": True,
        "started_at": _iso_now(),
        "ready_at": _iso_now(),
        "hooks": [],
    }
    app.state.health_warnings = []
    app.state.notifier_worker = SimpleNamespace(
        running_workers=1,
        queue_size=0,
        max_queue_size=8,
    )
    app.state.ctx = SimpleNamespace(notifier_worker=app.state.notifier_worker)


def test_single_container_all_client_keeps_probe_errors_in_response(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        assert client._transport.raise_server_exceptions is False


def test_metrics_is_closed_by_default_without_metrics_token(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch, metrics_token=None) as client:
        statuses = {path: client.get(path).status_code for path in [*FORMAL_PROBE_PATHS, *COMPAT_PROBE_PATHS]}

    assert statuses.pop("/metrics") == 403
    # 健康探针不受 METRICS_TOKEN 影响，照常不带 token 访问。
    assert all(status in {200, 503} for status in statuses.values()), statuses


def test_metrics_probe_contract_does_not_allow_503() -> None:
    statuses = {"/health": 503, "/metrics": 503}
    compat_failures = _collect_compat_probe_failures(statuses)

    assert compat_failures == {"/metrics": 503}


def test_single_container_all_exposes_formal_probe_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        statuses = {path: client.get(path).status_code for path in [*FORMAL_PROBE_PATHS, *COMPAT_PROBE_PATHS]}

    compat_failures = _collect_compat_probe_failures(statuses)
    unexpected_formal_statuses = {path: status for path, status in statuses.items() if path in FORMAL_PROBE_PATHS and status not in {200, 503, 404}}
    missing_formal_probes = [path for path, status in statuses.items() if path in FORMAL_PROBE_PATHS and status == 404]

    assert not compat_failures, f"兼容探针/观测出口被误伤：{compat_failures}"
    assert not unexpected_formal_statuses, f"正式 probe 已挂出但合同/状态不对：{unexpected_formal_statuses}"
    assert not missing_formal_probes, f"正式 probe 尚未挂出：{missing_formal_probes}"


def test_single_container_all_runtime_probes_follow_formal_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        responses = {path: client.get(path) for path in [*FORMAL_PROBE_PATHS, "/health"]}

    livez = _assert_formal_probe_contract("/livez", responses["/livez"])
    readyz = _assert_formal_probe_contract("/readyz", responses["/readyz"])
    startupz = _assert_formal_probe_contract("/startupz", responses["/startupz"])
    health, _ = _assert_health_aligns_with_readyz(responses["/health"], responses["/readyz"])

    assert livez["status"] in {"ok", "failed"}
    assert startupz["status"] in {"starting", "ok", "failed"}
    assert health["status"] == readyz["status"]


def test_readyz_and_health_surface_degraded_optional_capabilities(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        _stamp_all_role_ready_state(client.app)
        client.app.state.health_warnings = [
            "optional_service_degraded: crawler",
            "optional_service_degraded: dashboard_health",
        ]

        ready_response = client.get("/readyz")
        health_response = client.get("/health")

    health_payload, ready_payload = _assert_health_aligns_with_readyz(health_response, ready_response)
    assert ready_response.status_code == 200
    assert ready_payload["status"] == "degraded"
    assert _normalize_reasons(ready_payload) == ["optional_capability_degraded"]
    assert health_payload["degraded"] is True


def test_readyz_and_health_reject_missing_worker_critical_signals(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        _stamp_all_role_ready_state(client.app)
        client.app.state.notifier_worker = SimpleNamespace(
            running_workers=0,
            queue_size=0,
            max_queue_size=8,
        )
        client.app.state.ctx = None

        ready_response = client.get("/readyz")
        health_response = client.get("/health")

    _, ready_payload = _assert_health_aligns_with_readyz(health_response, ready_response)
    reasons = _normalize_reasons(ready_payload)
    assert ready_response.status_code == 503
    assert ready_payload["status"] == "not_ready"
    assert reasons == ["worker_loop_unavailable"], f"缺失 worker 关键职责时必须映射成稳定 machine code: {reasons!r}"


def test_startupz_reports_starting_and_failed_phases_with_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        client.app.state.startup_report = {
            "ok": True,
            "started_at": _iso_now(),
            "hooks": [],
        }
        starting_response = client.get("/startupz")

        client.app.state.startup_report = {
            "ok": False,
            "started_at": _iso_now(),
            "failed_critical": "preflight",
            "hooks": [
                {
                    "phase": "startup",
                    "name": "preflight",
                    "critical": True,
                    "status": "fail",
                    "error": "ConfigurationError: boom",
                }
            ],
        }
        failed_response = client.get("/startupz")

    starting_payload = _assert_formal_probe_contract("/startupz", starting_response)
    failed_payload = _assert_formal_probe_contract("/startupz", failed_response)

    assert starting_response.status_code == 503
    assert starting_payload["status"] == "starting"
    assert starting_payload["phase"] in {"bootstrap", "dependency_init", "role_init"}
    assert _normalize_reasons(starting_payload) == ["startup_incomplete"]

    assert failed_response.status_code == 503
    assert failed_payload["status"] == "failed"
    assert failed_payload["phase"] in {"dependency_init", "role_init", "steady"}
    assert _normalize_reasons(failed_payload) == ["bootstrap_failed"]


def test_single_container_formal_probes_canonicalize_free_text_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        _stamp_all_role_ready_state(client.app)
        client.app.state.health_warnings = [
            "config_error: broken_env",
            "safe_mode: rescue_mode_enabled",
            "optional_service_degraded: crawler",
        ]
        client.app.state.startup_report = {
            "ok": False,
            "started_at": _iso_now(),
            "failed_critical": "preflight",
            "hooks": [
                {
                    "phase": "startup",
                    "name": "mediahelp runtime: init",
                    "critical": False,
                    "status": "degraded",
                    "error": "RuntimeError: ignored",
                }
            ],
        }

        ready_response = client.get("/readyz")
        startup_response = client.get("/startupz")

    ready_payload = _assert_formal_probe_contract("/readyz", ready_response)
    startup_payload = _assert_formal_probe_contract("/startupz", startup_response)
    assert _normalize_reasons(ready_payload) == ["bootstrap_failed", "fail_open_active"]
    assert _normalize_reasons(startup_payload) == ["bootstrap_failed"]


@pytest.mark.skip(
    reason="交付形态不变量：本项目只以单容器 APP_ROLE=all 交付，preflight 会拒绝 APP_ROLE=api 启动"
    "（见 bootstrap/bootstrap_preflight.py 的 _enforce_role_all_guard）。"
    "api-only probe 面契约保留但休眠；若将来恢复 split 部署需先移除该 guard 再解除 skip。"
)
def test_api_role_does_not_expose_formal_runtime_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_api_only_client(monkeypatch) as client:
        responses = {path: client.get(path) for path in [*FORMAL_PROBE_PATHS, *COMPAT_PROBE_PATHS]}

    statuses = {path: response.status_code for path, response in responses.items()}

    assert {path: statuses[path] for path in FORMAL_PROBE_PATHS} == {
        "/livez": 404,
        "/readyz": 404,
        "/startupz": 404,
    }
    health_payload = _extract_success_payload(responses["/health"])
    assert statuses["/health"] == 503
    assert health_payload["status"] == "not_ready"
    assert _normalize_reasons(health_payload) == ["api_surface_unavailable"]
    assert statuses["/metrics"] == 200


def test_readyz_treats_metrics_as_optional_observability_surface(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        _stamp_all_role_ready_state(client.app)
        client.app.state.service_manager = None
        client.app.router.routes[:] = [route for route in client.app.router.routes if getattr(route, "path", None) != "/metrics"]

        ready_response = client.get("/readyz")
        health_response = client.get("/health")

    _, ready_payload = _assert_health_aligns_with_readyz(health_response, ready_response)
    assert ready_response.status_code == 200
    assert ready_payload["status"] == "degraded"
    assert _normalize_reasons(ready_payload) == ["metrics_unavailable"]
