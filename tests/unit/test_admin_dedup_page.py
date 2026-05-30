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

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup.api.base as dedup_api_base
import services.dedup.api.sources as sources_api
from admin.routes_base import get_admin_user
from core.bootstrap import create_app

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
