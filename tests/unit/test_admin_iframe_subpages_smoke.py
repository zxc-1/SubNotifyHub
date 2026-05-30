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


@pytest.mark.skipif(not (Path(__file__).resolve().parents[2] / "frontend" / "dist" / ".vite" / "manifest.json").exists(), reason="SPA not built")
def test_iframe_admin_subpages_render_key_runtime_markers() -> None:
    """所有 admin 子页面现在返回 SPA HTML (Vue 3 接管渲染)。"""
    spa_pages = ["/admin/hotlist", "/admin/dedup", "/admin/crawler", "/admin/config"]

    with _make_client() as client:
        for path in spa_pages:
            response = client.get(path)
            assert response.status_code == 200, f"{path} returned {response.status_code}"
            text = response.text
            assert '<div id="app">' in text, f"{path} missing SPA mount point"
            assert '<script type="module"' in text, f"{path} missing module script"
            assert "/assets/" in text, f"{path} missing /assets/ reference"


def test_favicon_redirect_available() -> None:
    with _make_client() as client:
        response = client.get("/favicon.ico", follow_redirects=False)
        assert response.status_code == 302, response.text
        assert response.headers.get("location") == "/static/img/icon.png"
