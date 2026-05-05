from __future__ import annotations

from fastapi import Request
from fastapi.responses import RedirectResponse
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


def test_login_flash_json_is_valid_inline_javascript() -> None:
    app = create_app()

    @app.get("/__test/set-login-flash")
    async def _set_login_flash(request: Request) -> RedirectResponse:
        request.session["flash"] = {"title": "未登录或登录已过期", "body": "请重新登录后再保存/操作。"}
        return RedirectResponse("/admin/login")

    with TestClient(app) as client:
        response = client.get("/__test/set-login-flash")

        assert response.status_code == 200
        assert "window.__FLASH__ = {" in response.text
        assert "&#34;" not in response.text
