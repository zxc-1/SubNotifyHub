from __future__ import annotations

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


def test_iframe_admin_subpages_render_key_runtime_markers() -> None:
    expected = {
        "/admin/hotlist": ['id="subsGrid"', 'id="addSubChatId"', "__HOTLIST_BOOTSTRAP__"],
        "/admin/dedup": ['id="page-duplicates"', 'id="page-monitor"', 'id="page-settings"', "admin_dedup/src/main.js"],
        "/admin/crawler": ['id="page-wall"', 'id="posterGrid"', "admin_crawler/src/main.js"],
    }
    config_page_variants = [
        ['id="saveConfigBtn"', 'id="telegram_chat_id"', 'id="cloud115_cookie"'],
        ['id="btnApplyChanges"', 'id="serviceRail"', 'id="workspace"', "admin_config/src/main.js"],
    ]

    with _make_client() as client:
        for path, markers in expected.items():
            response = client.get(path)
            assert response.status_code == 200, path
            text = response.text
            for marker in markers:
                assert marker in text, f"{path} missing marker {marker}"

        response = client.get("/admin/config")
        assert response.status_code == 200, "/admin/config"
        text = response.text
        assert any(all(marker in text for marker in variant) for variant in config_page_variants), "/admin/config missing known runtime markers"


def test_favicon_redirect_available() -> None:
    with _make_client() as client:
        response = client.get("/favicon.ico", follow_redirects=False)
        assert response.status_code == 302, response.text
        assert response.headers.get("location") == "/static/img/icon.png"
