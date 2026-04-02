from pathlib import Path


def test_dashboard_loader_imports_emby_provider() -> None:
    text = Path("services/pages/dashboard_service_loader.py").read_text(encoding="utf-8")

    assert "from services.pages.dashboard.providers_emby import load_emby_recent_added" in text
    assert "async def _load_emby_recent_added" not in text
