from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8", errors="ignore")


@pytest.mark.contract
def test_dashboard_shell_uses_iframe_subpage_for_home() -> None:
    html = _read("templates/dashboard.html")

    assert 'id="page-home"' in html
    assert 'data-src="/admin/dashboard-home"' in html
    assert '<section class="hero">' not in html


@pytest.mark.contract
def test_dashboard_shell_no_longer_loads_home_specific_runtime() -> None:
    html = _read("templates/dashboard.html")

    assert "dashboard-api.js" not in html
    assert "loadChartJS" not in html
    assert "chart.umd.min.js" not in html


@pytest.mark.contract
@pytest.mark.skipif(
    not (ROOT / "templates" / "pages" / "admin_dashboard.html").exists(),
    reason="SPA migration: admin_dashboard.html no longer required",
)
def test_dashboard_home_iframe_template_owns_dashboard_runtime() -> None:
    path = ROOT / "templates" / "pages" / "admin_dashboard.html"
    html = path.read_text(encoding="utf-8", errors="ignore")
    assert "admin_dashboard/style.css" in html
    assert "vendor/chart.umd.min.js" in html
    assert 'type="module"' in html
    assert "admin_dashboard/src/main.js" in html
    assert "data-skeleton" in html
    assert "stats.media_total" in html
    assert "stats.weekly_additions" in html
    assert "data-poster-id=" in html


@pytest.mark.contract
def test_routes_pages_declares_dashboard_home_route() -> None:
    """SPA 迁移后 routes_pages 仍声明 /admin/dashboard-home 路由（SPA 入口）。"""
    text = _read("admin/routes_pages.py")

    assert "/admin/dashboard-home" in text


@pytest.mark.contract
@pytest.mark.skipif(
    not (ROOT / "static" / "admin_dashboard" / "src" / "main.js").exists(),
    reason="SPA migration: legacy admin_dashboard static JS removed",
)
def test_dashboard_runtime_keeps_theme_bridge_and_poster_command_hook() -> None:
    common_js = _read("static/js/common.js")
    main_js = _read("static/admin_dashboard/src/main.js")
    recent_js = _read("static/admin_dashboard/src/pages/recent.js")

    assert "window.ThemeManager = ThemeManager" in common_js
    assert "dispatchEvent(new FrameCustomEvent('themechange'" in common_js
    assert "cmd:open-poster" in main_js
    assert "Recent.openPosterById" in main_js
    assert "export function openPosterById" in recent_js
