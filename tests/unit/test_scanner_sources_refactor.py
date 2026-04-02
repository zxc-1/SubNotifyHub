from pathlib import Path


def test_scanner_sources_imports_cloud115_adapter() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "from .scanner_sources_cloud115 import scan_cloud115_source" in text
    assert "async def scan_cloud115(" in text


def test_scanner_sources_imports_emby_adapter() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "from .scanner_sources_emby import scan_emby_source" in text
    assert "async def scan_emby(" in text
