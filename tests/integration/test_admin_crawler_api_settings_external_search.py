from __future__ import annotations

from fastapi.testclient import TestClient

from tests.integration.admin_crawler_api_fixtures import StubUsecase
from tests.integration.admin_crawler_api_fixtures import client as client_fixture
from tests.integration.admin_crawler_api_fixtures import stub_uc as stub_uc_fixture
from tests.integration.test_admin_crawler_api import _ok_data

client = client_fixture
stub_uc = stub_uc_fixture


def test_settings_get_returns_default_search_providers(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set("config_get", {"ok": True, "data": {}, "meta": {}, "error": None})

    resp = client.get("/admin/crawler/api/settings")

    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["searchProviders"] == [
        {"name": "JavDB", "url": "https://javdb.com/search?q=%s&f=all"},
        {"name": "JavBus", "url": "https://www.javbus.com/search/%s"},
        {"name": "JavLib", "url": "https://www.javlibrary.com/cn/vl_searchbyid.php?keyword=%s"},
        {"name": "missav", "url": "https://missav.com/search/%s"},
    ]


def test_settings_update_search_providers_writes_canonical_patch_only(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "config_update",
        {
            "ok": True,
            "data": {
                "external_search": {
                    "providers": [
                        {"name": "JavDB", "url": "https://javdb.com/search?q=%s&f=all"},
                        {"name": "Custom", "url": "http://example.test/search/%s"},
                    ]
                }
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.post(
        "/admin/crawler/api/settings",
        json={
            "searchProviders": [
                {"name": " JavDB ", "url": " https://javdb.com/search?q=%s&f=all "},
                {"name": "Custom", "url": "http://example.test/search/%s"},
                {"name": "javdb", "url": "https://duplicate.example/%s"},
            ]
        },
    )

    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["searchProviders"] == [
        {"name": "JavDB", "url": "https://javdb.com/search?q=%s&f=all"},
        {"name": "Custom", "url": "http://example.test/search/%s"},
    ]
    update_calls = [c for c in stub_uc.calls if c[0] == "config_update"]
    assert update_calls, "config_update was not called"
    _name, kwargs = update_calls[-1]
    assert kwargs["patch"] == {
        "external_search": {
            "providers": [
                {"name": "JavDB", "url": "https://javdb.com/search?q=%s&f=all"},
                {"name": "Custom", "url": "http://example.test/search/%s"},
            ]
        }
    }
    assert "searchProviders" not in kwargs["patch"]
    assert {"deliver_defaults", "deliver_115", "deliver_cd2", "browser", "deliver"}.isdisjoint(kwargs["patch"])


def test_settings_update_search_providers_rejects_invalid_without_writing_overrides(client: TestClient, stub_uc: StubUsecase) -> None:
    resp = client.post(
        "/admin/crawler/api/settings",
        json={
            "searchProviders": [
                {"name": "Bad", "url": "javascript:alert(1)"},
                {"name": "Multi", "url": "https://example.test/%s/%s"},
                {"name": "NoPlaceholder", "url": "https://example.test/search"},
                {"name": "Bad\nName", "url": "https://example.test/%s"},
            ]
        },
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "INVALID_SEARCH_PROVIDERS"
    assert all(name != "config_update" for name, _kwargs in stub_uc.calls)


def test_settings_update_search_providers_allows_explicit_empty_list(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "config_update",
        {"ok": True, "data": {"external_search": {"providers": []}}, "meta": {}, "error": None},
    )

    resp = client.post("/admin/crawler/api/settings", json={"searchProviders": []})

    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["searchProviders"] == []
    update_calls = [c for c in stub_uc.calls if c[0] == "config_update"]
    assert update_calls, "config_update was not called"
    _name, kwargs = update_calls[-1]
    assert kwargs["patch"] == {"external_search": {"providers": []}}
