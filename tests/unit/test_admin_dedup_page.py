# -*- coding: utf-8 -*-
"""Admin dedup (媒体管理) page smoke + 资源契约。

SPA 迁移完成后, 旧 SSR 模板和 static/admin_dedup/ 已删除。
本文件保留:
  - GET /admin/dedup 200 (SPA 入口)
  - 旧资源已删除的断言
  - 后端 API 行为测试
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup.api.base as dedup_api_base
import services.dedup.api.sources as sources_api
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.emby_gateway import EmbyGateway

ROOT = Path(__file__).resolve().parents[2]


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[dedup_api_base.get_admin_user] = _admin_user
    return TestClient(app)


# --------------------------------------------------------------------------- #
# 路由 & 渲染
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(not (Path(__file__).resolve().parents[2] / "frontend" / "dist" / ".vite" / "manifest.json").exists(), reason="SPA not built")
def test_admin_dedup_page_renders_new_template() -> None:
    """`/admin/dedup` 200, 返回 SPA HTML (Vue 3 已接管渲染)。"""
    with _make_client() as client:
        response = client.get("/admin/dedup")
        assert response.status_code == 200, response.text[:500]
        text = response.text
        # SPA 挂载点
        assert '<div id="app">' in text
        # Vite 构建产物
        assert '<script type="module"' in text
        assert "/assets/" in text


def test_admin_dedup_template_drops_legacy_assets() -> None:
    """旧 SSR 模板已删除（SPA 迁移完成）。"""
    assert not (ROOT / "templates" / "pages" / "admin_dedup.html").exists()


def test_legacy_dedup_assets_are_deleted() -> None:
    """P5 删除目标: 老 css/js 真实物理消失。"""
    assert not (ROOT / "static" / "css" / "dedup.css").exists()
    assert not (ROOT / "static" / "js" / "dedup.js").exists()


def test_admin_dedup_legacy_static_dir_removed() -> None:
    """SPA 迁移完成后, static/admin_dedup/ 目录已删除。"""
    assert not (ROOT / "static" / "admin_dedup").exists()


# --------------------------------------------------------------------------- #
# 后端 API 行为
# --------------------------------------------------------------------------- #


def test_dedup_sources_unconfigured_probes_use_business_error_envelope_without_http_400() -> None:
    """数据源选择器的"未配置"探测应返回业务错误 envelope，避免前端留下网络级红错。"""
    text = (ROOT / "services" / "dedup" / "api" / "sources.py").read_text(encoding="utf-8")
    assert "status_code=200" in text
    assert '"dedup.sources.cloud115_not_configured"' in text
    assert '"dedup.sources.emby_not_configured"' in text


def test_dedup_sources_unconfigured_probes_return_success_false_envelope_with_http_200(monkeypatch) -> None:
    """未配置数据源时应返回 200 + success=false，让 UI 显示业务提示而不是网络级报错。"""

    class _ConfigProvider:
        @staticmethod
        def get_emby_config():
            return "", ""

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return None

        @staticmethod
        def get_config_provider():
            return _ConfigProvider()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        cloud115 = client.get("/admin/api/dedup/sources/115/downpaths")
        assert cloud115.status_code == 200
        assert cloud115.json()["success"] is False
        assert cloud115.json()["error"]["code"] == "dedup.sources.cloud115_not_configured"

        emby = client.get("/admin/api/dedup/sources/emby/libraries")
        assert emby.status_code == 200
        assert emby.json()["success"] is False
        assert emby.json()["error"]["code"] == "dedup.sources.emby_not_configured"


def test_dedup_downpaths_parses_string_false_selected_flag(monkeypatch) -> None:
    """115 downpath selected flag may come from API wrappers as string bool."""

    class _Cloud115:
        async def list_downpath(self, *, force_refresh: bool):
            return [SimpleNamespace(file_id="123", name="Downloads", is_selected="false")]

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return _Cloud115()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/downpaths")

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["folders"] == [{"cid": 123, "name": "Downloads", "selected": False}]


def test_dedup_115_downpaths_reports_client_failure_when_cookie_is_configured(monkeypatch) -> None:
    """Configured Cloud115 cookie plus missing client means init failure, not missing configuration."""

    class _ConfigProvider:
        @staticmethod
        def get_cloud115_cookie():
            return "UID=already-configured"

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return None

        @staticmethod
        def get_config_provider():
            return _ConfigProvider()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/downpaths")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.cloud115_client_failed"


def test_dedup_115_downpaths_maps_cloud115_rate_limit_to_503(monkeypatch) -> None:
    """115 downpath temporary failures should be retryable, not permanent upstream failures."""

    class _Cloud115:
        async def list_downpath(self, *, force_refresh: bool):
            raise RuntimeError("429 Too Many Requests")

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return _Cloud115()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/downpaths")

    assert response.status_code == 503
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.cloud115_temporary"


def test_dedup_115_downpaths_rejects_non_list_payload(monkeypatch) -> None:
    """115 downpath payload must be a list, not silently coerced to an empty success response."""

    class _Cloud115:
        async def list_downpath(self, *, force_refresh: bool):
            return {"items": [{"file_id": "123", "name": "Downloads"}]}

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return _Cloud115()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/downpaths")

    assert response.status_code == 502
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.cloud115_invalid_response"


def test_dedup_115_downpaths_rejects_list_payload_when_all_entries_are_invalid(monkeypatch) -> None:
    """115 downpath items must carry a valid file_id, not be silently filtered to empty success."""

    class _Cloud115:
        async def list_downpath(self, *, force_refresh: bool):
            return [SimpleNamespace(file_id="", name="Broken")]

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return _Cloud115()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/downpaths")

    assert response.status_code == 502
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.cloud115_invalid_response"


def test_dedup_115_downpaths_rejects_list_payload_when_any_entry_is_invalid(monkeypatch) -> None:
    """Invalid 115 downpath items should not be silently dropped from an otherwise successful response."""

    class _Cloud115:
        async def list_downpath(self, *, force_refresh: bool):
            return [
                SimpleNamespace(file_id="123", name="Downloads", is_selected=False),
                SimpleNamespace(file_id="", name="Broken", is_selected=False),
            ]

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return _Cloud115()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/downpaths")

    assert response.status_code == 502
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.cloud115_invalid_response"


def test_dedup_115_folders_rejects_negative_cid() -> None:
    """115 directory browser should reject negative cid at the API boundary."""
    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/folders?cid=-1")

    assert response.status_code == 422
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "VALIDATION_ERROR"


def test_dedup_115_folders_reports_client_failure_when_cookie_is_configured(monkeypatch) -> None:
    """Configured Cloud115 cookie plus missing folders client means init failure, not missing configuration."""

    class _ConfigProvider:
        @staticmethod
        def get_cloud115_cookie():
            return "UID=already-configured"

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return None

        @staticmethod
        def get_config_provider():
            return _ConfigProvider()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/folders")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.cloud115_client_failed"


def test_dedup_115_folders_rejects_non_list_payload(monkeypatch) -> None:
    """115 folder browse payload must be a list, not silently coerced to an empty success response."""

    class _Cloud115:
        async def list_child_folders(self, *, cid: int, offset: int, limit: int):  # noqa: ARG002
            return {"items": [{"file_id": "456", "name": "TV"}]}, 1

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return _Cloud115()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/folders?cid=123")

    assert response.status_code == 502
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.cloud115_invalid_response"


def test_dedup_115_folders_rejects_list_payload_when_all_entries_are_invalid(monkeypatch) -> None:
    """115 folder items must carry a valid file_id, not be silently filtered to empty success."""

    class _Cloud115:
        async def list_child_folders(self, *, cid: int, offset: int, limit: int):  # noqa: ARG002
            return [SimpleNamespace(file_id="", name="Broken")], 1

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return _Cloud115()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/folders?cid=123")

    assert response.status_code == 502
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.cloud115_invalid_response"


def test_dedup_115_folders_rejects_list_payload_when_any_entry_is_invalid(monkeypatch) -> None:
    """Invalid 115 folder items should not be silently dropped from an otherwise successful response."""

    class _Cloud115:
        async def list_child_folders(self, *, cid: int, offset: int, limit: int):  # noqa: ARG002
            return [
                SimpleNamespace(file_id="456", name="TV"),
                SimpleNamespace(file_id="", name="Broken"),
            ], 2

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return _Cloud115()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/folders?cid=123")

    assert response.status_code == 502
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.cloud115_invalid_response"


def test_dedup_115_folders_maps_timeout_to_503(monkeypatch) -> None:
    """115 folder browse timeout should be reported as a retryable temporary failure."""

    class _Cloud115:
        async def list_child_folders(self, *, cid: int, offset: int, limit: int):
            raise TimeoutError("timed out while browsing 115")

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return _Cloud115()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/115/folders?cid=123")

    assert response.status_code == 503
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.cloud115_temporary"


def test_dedup_emby_libraries_filters_locations_to_strings(monkeypatch) -> None:
    """Emby library locations should be normalized to response-schema-safe strings."""

    class _ConfigProvider:
        @staticmethod
        def get_emby_config():
            return "http://emby.test", "api-key"

    class _EmbyOps:
        async def list_libraries(self):
            return [
                {
                    "Name": "Movies",
                    "CollectionType": "movies",
                    "Locations": ["/data/movies", 123, None, {"bad": "shape"}, "  /data/extra  ", "   "],
                }
            ]

    class _Bootstrap:
        @staticmethod
        def get_config_provider():
            return _ConfigProvider()

        @staticmethod
        def get_emby_ops():
            return _EmbyOps()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/emby/libraries")

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["libraries"] == [
        {
            "name": "Movies",
            "collection_type": "movies",
            "item_id": None,
            "locations": ["/data/movies", "/data/extra"],
        }
    ]


def test_dedup_emby_libraries_rejects_non_list_payload(monkeypatch) -> None:
    """Emby VirtualFolders must be a list, not silently coerced to an empty success response."""

    class _ConfigProvider:
        @staticmethod
        def get_emby_config():
            return "http://emby.test", "api-key"

    class _EmbyOps:
        async def list_libraries(self):
            return {"Items": [{"Name": "Movies"}]}

    class _Bootstrap:
        @staticmethod
        def get_config_provider():
            return _ConfigProvider()

        @staticmethod
        def get_emby_ops():
            return _EmbyOps()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/emby/libraries")

    assert response.status_code == 502
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.emby_invalid_response"


def test_dedup_emby_libraries_rejects_list_payload_when_all_entries_are_invalid(monkeypatch) -> None:
    """Emby VirtualFolders items must contain a valid Name, not be silently filtered to empty success."""

    class _ConfigProvider:
        @staticmethod
        def get_emby_config():
            return "http://emby.test", "api-key"

    class _EmbyOps:
        async def list_libraries(self):
            return [{"CollectionType": "movies"}]

    class _Bootstrap:
        @staticmethod
        def get_config_provider():
            return _ConfigProvider()

        @staticmethod
        def get_emby_ops():
            return _EmbyOps()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/emby/libraries")

    assert response.status_code == 502
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.emby_invalid_response"


def test_dedup_emby_libraries_rejects_list_payload_when_any_entry_is_invalid(monkeypatch) -> None:
    """Invalid Emby library items should not be silently dropped from an otherwise successful response."""

    class _ConfigProvider:
        @staticmethod
        def get_emby_config():
            return "http://emby.test", "api-key"

    class _EmbyOps:
        async def list_libraries(self):
            return [
                {"Name": "Movies", "CollectionType": "movies"},
                {"CollectionType": "tvshows"},
            ]

    class _Bootstrap:
        @staticmethod
        def get_config_provider():
            return _ConfigProvider()

        @staticmethod
        def get_emby_ops():
            return _EmbyOps()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/emby/libraries")

    assert response.status_code == 502
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.emby_invalid_response"


def test_dedup_emby_libraries_maps_upstream_http_failure_to_502(monkeypatch) -> None:
    """Configured Emby with upstream HTTP failure should not look like an empty library list."""

    class _ConfigProvider:
        @staticmethod
        def get_emby_config():
            return "http://emby.test", "api-key"

    class _Response:
        status_code = 500

        def json(self):
            return {"error": "server failed"}

    class _Http:
        async def get(self, *_args, **_kwargs):
            return _Response()

    gateway = EmbyGateway("http://emby.test", "api-key")
    gateway._http_client = _Http()

    class _Bootstrap:
        @staticmethod
        def get_config_provider():
            return _ConfigProvider()

        @staticmethod
        def get_emby_ops():
            return gateway

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/emby/libraries")

    assert response.status_code == 502
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.emby_upstream_failed"


def test_dedup_emby_libraries_reports_http_client_initialization_failure(monkeypatch) -> None:
    """Configured Emby with no usable HTTP client should not look like an empty library list."""

    class _ConfigProvider:
        @staticmethod
        def get_emby_config():
            return "http://emby.test", "api-key"

    gateway = EmbyGateway("http://emby.test", "api-key")

    async def _missing_http_client():
        return None

    gateway._get_http_client = _missing_http_client  # type: ignore[method-assign]

    class _Bootstrap:
        @staticmethod
        def get_config_provider():
            return _ConfigProvider()

        @staticmethod
        def get_emby_ops():
            return gateway

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        response = client.get("/admin/api/dedup/sources/emby/libraries")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.sources.emby_libraries_failed"
