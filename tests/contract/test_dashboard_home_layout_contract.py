from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


@pytest.mark.contract
def test_dashboard_home_shell_no_longer_renders_quick_action_shortcuts() -> None:
    html = _read_text(ROOT / "templates" / "dashboard.html")

    assert "quick-actions-panel" not in html
    assert "quick-action-card" not in html
    assert "data-quick-page" not in html


@pytest.mark.contract
def test_responsive_shell_does_not_override_dashboard_sidebar_width_globally() -> None:
    css = _read_text(ROOT / "static" / "css" / "responsive.css")
    pre_media = css.split("@media", 1)[0]

    assert ".side-col" not in pre_media, (
        "responsive.css 不应该在全局基础层直接覆盖 dashboard 的 .side-col；"
        "否则桌面端右栏会被撑成整行宽度。"
    )
