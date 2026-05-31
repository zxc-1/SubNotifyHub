from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


@pytest.mark.contract
def test_spa_entry_template_does_not_reintroduce_legacy_iframe_loader() -> None:
    html = _read_text(ROOT / "templates" / "index.html.j2")

    forbidden_inline_markers = [
        "document.createElement('iframe')",
        'document.createElement("iframe")',
        ".nav a[data-page]",
        "ensureSubpageLoaded(",
        "switchPage(",
        "data-src=",
    ]
    offenders = [marker for marker in forbidden_inline_markers if marker in html]
    assert not offenders, "SPA entry should stay a Vue mount shell; route/page loading belongs to Vue Router."
