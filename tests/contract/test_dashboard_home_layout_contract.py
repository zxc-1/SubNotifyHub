from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


@pytest.mark.contract
def test_spa_entry_shell_no_legacy_quick_action_shortcuts() -> None:
    html = _read_text(ROOT / "templates" / "index.html.j2")

    assert "quick-actions-panel" not in html
    assert "quick-action-card" not in html
    assert "data-quick-page" not in html
