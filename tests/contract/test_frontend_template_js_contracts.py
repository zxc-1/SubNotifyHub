from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _extract_data_srcs(html: str) -> set[str]:
    import re

    return set(re.findall(r'data-src=["\']([^"\']+)["\']', html))


@pytest.mark.contract
def test_dashboard_shell_keeps_iframe_model_and_not_inline_nav_loader() -> None:
    html = _read_text(ROOT / "templates" / "dashboard.html")

    expected_pages = {
        "/admin/hotlist",
        "/admin/config",
        "/admin/dedup",
        "/admin/crawler",
    }
    assert expected_pages.issubset(_extract_data_srcs(html))

    forbidden_inline_markers = [
        "document.createElement('iframe')",
        'document.createElement("iframe")',
        ".nav a[data-page]",
        "ensureSubpageLoaded(",
        "switchPage(",
    ]
    offenders = [marker for marker in forbidden_inline_markers if marker in html]
    assert not offenders, "dashboard.html should remain a shell-only template; move nav/iframe behavior into dashboard.js"
