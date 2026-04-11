from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core.bootstrap import create_app
from settings.runtime import reload_settings, set_settings

FORMAL_PROBE_PATHS = ["/livez", "/readyz", "/startupz"]
COMPAT_PROBE_PATHS = ["/health", "/metrics"]


def _make_single_container_all_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("APP_ROLE", "all")
    set_settings(None)
    reload_settings()
    app = create_app()
    return TestClient(app)


def test_single_container_all_exposes_formal_probe_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        statuses = {
            path: client.get(path).status_code
            for path in [*FORMAL_PROBE_PATHS, *COMPAT_PROBE_PATHS]
        }

    compat_failures = {
        path: status
        for path, status in statuses.items()
        if path in COMPAT_PROBE_PATHS and status not in {200, 503}
    }
    unexpected_formal_statuses = {
        path: status
        for path, status in statuses.items()
        if path in FORMAL_PROBE_PATHS and status not in {200, 503, 404}
    }
    missing_formal_probes = [path for path, status in statuses.items() if path in FORMAL_PROBE_PATHS and status == 404]

    assert not compat_failures, f"兼容探针/观测出口被误伤：{compat_failures}"
    assert not unexpected_formal_statuses, (
        "正式 probe 已挂出但合同/状态不对："
        f"{unexpected_formal_statuses}"
    )
    assert not missing_formal_probes, f"正式 probe 尚未挂出：{missing_formal_probes}"
