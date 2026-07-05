from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core.bootstrap import create_app
from settings.runtime import reload_settings, set_settings


@pytest.mark.skip(
    reason="交付形态不变量：本项目只以单容器 APP_ROLE=all 交付，preflight 会拒绝 APP_ROLE=worker 启动"
    "（见 bootstrap/bootstrap_preflight.py 的 _enforce_role_all_guard）。"
    "worker 极简 HTTP 面契约保留但休眠；若将来恢复 split 部署需先移除该 guard 再解除 skip。"
)
def test_worker_role_keeps_minimal_health_route(monkeypatch) -> None:
    monkeypatch.setenv("APP_ROLE", "worker")
    set_settings(None)
    reload_settings()

    app = create_app()

    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["ok"] is True
        assert data["role"] == "worker"
        assert "/health" in data["detail"]

        admin_resp = client.get("/admin/")
        assert admin_resp.status_code == 404
