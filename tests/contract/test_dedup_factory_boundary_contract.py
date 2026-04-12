from __future__ import annotations

from pathlib import Path


def test_dedup_api_modules_do_not_import_private_factory_helpers() -> None:
    for path in (
        "services/dedup/api/config.py",
        "services/dedup/api/scan.py",
        "services/dedup/api/sources.py",
    ):
        source = Path(path).read_text(encoding="utf-8")
        assert "_get_cloud115_cookie" not in source
        assert "_get_emby_config" not in source


def test_factory_no_longer_keeps_gateway_like_owners() -> None:
    source = Path("services/dedup/factory.py").read_text(encoding="utf-8")
    assert "class Cloud115ClientAdapter" not in source
    assert "class EmbySpaceOps" not in source
    assert "def get_cloud115_file_ops" not in source
    assert "def create_cleaner_with_client" not in source
    assert "def _get_cloud115_cookie" not in source
    assert "def _get_emby_config" not in source


def test_dedup_consumers_use_public_bootstrap_only() -> None:
    expected_banned_imports = {
        "services/dedup/api/config.py": ["from services.dedup.factory import"],
        "services/dedup/api/scan.py": ["from services.dedup.factory import"],
        "services/dedup/api/sources.py": ["from services.dedup.factory import"],
        "services/dedup/services/file_ops.py": ["from ..factory import get_cloud115_file_ops"],
        "services/dedup/services/scanner_sources_cloud115.py": ["from ..factory import get_cloud115_client"],
        "services/dedup/services/cleaner.py": ["from ..factory import create_cleaner_with_client"],
    }
    for path, banned_markers in expected_banned_imports.items():
        source = Path(path).read_text(encoding="utf-8")
        for marker in banned_markers:
            assert marker not in source
