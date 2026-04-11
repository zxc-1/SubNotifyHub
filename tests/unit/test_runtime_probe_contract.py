from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core.bootstrap import create_app
from settings.runtime import reload_settings, set_settings


def _make_single_container_all_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("APP_ROLE", "all")
    set_settings(None)
    reload_settings()
    app = create_app()
    return TestClient(app)


@pytest.mark.parametrize("path", ["/livez", "/readyz", "/startupz", "/health", "/metrics"])
def test_single_container_all_exposes_formal_probe_routes(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        response = client.get(path)

    assert response.status_code in {200, 503}, f"{path} 尚未落地正式 probe 合同，当前 status={response.status_code}"
