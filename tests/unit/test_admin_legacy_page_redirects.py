from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from core.bootstrap import create_app


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    return TestClient(app)


def test_legacy_pages_redirect_to_admin_config():
    with _make_client() as c:
        r = c.get("/admin/settings", follow_redirects=False)
        assert r.status_code in (301, 302, 307, 308)
        assert r.headers.get("location") == "/admin/config#settings"

        r = c.get("/admin/forward", follow_redirects=False)
        assert r.status_code in (301, 302, 307, 308)
        assert r.headers.get("location") == "/admin/config#forward"

        r = c.get("/admin/tgbot", follow_redirects=False)
        assert r.status_code in (301, 302, 307, 308)
        assert r.headers.get("location") == "/admin/config#telegram"

        r = c.get("/admin/bot", follow_redirects=False)
        assert r.status_code in (301, 302, 307, 308)
        assert r.headers.get("location") == "/admin/config#telegram"


def test_admin_home_redirects_unauthenticated_browser_to_login() -> None:
    app = create_app()

    with TestClient(app) as client:
        for path in ("/admin", "/"):
            response = client.get(path, follow_redirects=False)

            assert response.status_code == 302, path
            assert response.headers.get("location") == "/admin/login"


@pytest.mark.skipif(not (Path(__file__).resolve().parents[2] / "frontend" / "dist" / ".vite" / "manifest.json").exists(), reason="SPA not built")
def test_login_flash_json_is_valid_inline_javascript() -> None:
    """SPA 模式下 /admin/login 返回 SPA HTML, flash 由前端路由守卫处理。"""
    app = create_app()

    with TestClient(app) as client:
        response = client.get("/admin/login")

        assert response.status_code == 200
        text = response.text
        # SPA 挂载点
        assert '<div id="app">' in text
        # Vite 构建产物
        assert '<script type="module"' in text
        assert "/assets/" in text
