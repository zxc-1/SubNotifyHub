from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8", errors="ignore")


@pytest.mark.contract
def test_legacy_dashboard_shell_template_removed_after_spa_migration() -> None:
    assert not (ROOT / "templates" / "dashboard.html").exists()


@pytest.mark.contract
def test_spa_entry_template_owns_admin_html_shell() -> None:
    html = _read("templates/index.html.j2")

    assert '<div id="app"></div>' in html
    assert "{{ app_config | tojson }}" in html
    assert 'type="module"' in html
    assert "dashboard-api.js" not in html
    assert "chart.umd.min.js" not in html


@pytest.mark.contract
def test_routes_pages_declares_dashboard_home_route() -> None:
    """SPA 迁移后 routes_pages 仍声明 /admin/dashboard-home 路由（SPA 入口）。"""
    text = _read("admin/routes_pages.py")

    assert "/admin/dashboard-home" in text


@pytest.mark.contract
def test_templates_directory_is_not_public_static_mount() -> None:
    """Jinja templates are server-side sources, not public static assets."""
    text = _read("bootstrap/bootstrap_app_factory.py")

    assert 'app.mount("/templates"' not in text
