from __future__ import annotations

from pathlib import Path


def test_dashboard_loader_imports_emby_provider() -> None:
    text = Path("services/pages/dashboard_service_loader.py").read_text(encoding="utf-8")
    assert "from services.pages.dashboard.providers_emby import load_emby_recent_added" in text
    assert "async def _load_emby_recent_added" not in text


def test_dashboard_loader_no_longer_owns_health_and_label_helpers() -> None:
    text = Path("services/pages/dashboard_service_loader.py").read_text(encoding="utf-8")
    assert "def _get_service_health" not in text
    assert "def _label" not in text


def test_dashboard_loader_no_longer_owns_weekly_assembler() -> None:
    text = Path("services/pages/dashboard_service_loader.py").read_text(encoding="utf-8")
    assert "def _build_weekly_from_recent_items" not in text
