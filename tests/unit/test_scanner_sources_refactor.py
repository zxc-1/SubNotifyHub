from __future__ import annotations

from pathlib import Path


def test_scanner_sources_imports_cloud115_adapter() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "from .scanner_sources_cloud115 import scan_cloud115_source" in text
    assert "async def scan_cloud115(" in text


def test_scanner_sources_imports_emby_adapter() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "from .scanner_sources_emby import scan_emby_source" in text
    assert "async def scan_emby(" in text


def test_scanner_sources_imports_progress_notifier() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "from .scanner_source_progress import notify_source_progress" in text
    assert "async def _notify_source_progress" not in text


def test_scanner_sources_imports_enrich_and_filter_helpers() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "from .scanner_source_enrich import enrich_media_file" in text
    assert "from .scanner_source_filters import should_keep_115_file" in text
    assert "def _enrich_media_file" not in text
    assert "def _should_keep_115_file" not in text


def test_scanner_sources_file_is_only_adapter_selector() -> None:
    text = Path("services/dedup/services/scanner_sources.py").read_text(encoding="utf-8")
    assert "_consume_115_items" not in text
    assert "_load_emby_context" not in text
