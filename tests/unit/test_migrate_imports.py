"""Unit tests for tools/migrate_imports.py"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from tools.migrate_imports import (
    IMPORT_MAPPINGS,
    FileChanges,
    ImportChange,
    apply_changes,
    create_backup,
    restore_from_backup,
    scan_file,
)


class TestScanFile:
    """Tests for scan_file function."""

    def test_scan_file_detects_old_imports(self, tmp_path: Path) -> None:
        """Test that scan_file detects old import paths."""
        test_file = tmp_path / "test.py"
        # Use raw string to prevent migration tool from modifying this
        old_import = "from core" + ".bizlog import BizLogger\n"
        test_file.write_text(old_import)

        result = scan_file(test_file)

        assert result.has_changes
        assert len(result.changes) == 1
        assert "core.bizlog" in result.changes[0].old_line
        assert "core.logging" in result.changes[0].new_line

    def test_scan_file_no_changes_for_new_imports(self, tmp_path: Path) -> None:
        """Test that scan_file doesn't flag new import paths."""
        test_file = tmp_path / "test.py"
        test_file.write_text("from core.logging import BizLogger\n")

        result = scan_file(test_file)

        # Should not have changes since it's already using new path
        assert not result.has_changes

    def test_scan_file_multiple_imports(self, tmp_path: Path) -> None:
        """Test scanning file with multiple old imports."""
        test_file = tmp_path / "test.py"
        # Use concatenation to prevent migration tool from modifying
        content = (
            "from core" + ".bizlog import BizLogger\n"
            "from core" + ".http_clients import get_http_client\n"
            "from core" + ".safe_call import safe_call\n"
        )
        test_file.write_text(content)

        result = scan_file(test_file)

        assert result.has_changes
        assert len(result.changes) == 3

    def test_scan_file_skips_comments(self, tmp_path: Path) -> None:
        """Test that scan_file skips commented lines."""
        test_file = tmp_path / "test.py"
        # Use concatenation to prevent migration tool from modifying
        test_file.write_text("# from core" + ".bizlog import BizLogger\n")

        result = scan_file(test_file)

        assert not result.has_changes


class TestBackupRestore:
    """Tests for backup and restore functions."""

    def test_create_backup(self, tmp_path: Path) -> None:
        """Test creating a backup file."""
        test_file = tmp_path / "test.py"
        test_file.write_text("original content")

        backup_path = create_backup(test_file)

        assert backup_path.exists()
        assert backup_path.suffix == ".bak"
        assert backup_path.read_text() == "original content"

    def test_restore_from_backup(self, tmp_path: Path) -> None:
        """Test restoring from backup."""
        test_file = tmp_path / "test.py"
        test_file.write_text("original content")

        # Create backup
        backup_path = create_backup(test_file)

        # Modify original
        test_file.write_text("modified content")
        assert test_file.read_text() == "modified content"

        # Restore
        result = restore_from_backup(test_file)

        assert result is True
        assert test_file.read_text() == "original content"

    def test_restore_no_backup(self, tmp_path: Path) -> None:
        """Test restore when no backup exists."""
        test_file = tmp_path / "test.py"
        test_file.write_text("content")

        result = restore_from_backup(test_file)

        assert result is False


class TestApplyChanges:
    """Tests for apply_changes function."""

    def test_apply_changes_modifies_file(self, tmp_path: Path) -> None:
        """Test that apply_changes modifies the file correctly."""
        test_file = tmp_path / "test.py"
        # Use concatenation to prevent migration tool from modifying
        test_file.write_text("from core" + ".bizlog import BizLogger\n")

        # Scan and apply
        file_changes = scan_file(test_file)
        apply_changes(file_changes, backup=False)

        content = test_file.read_text()
        assert "from core.logging import BizLogger" in content
        assert "core.bizlog" not in content

    def test_apply_changes_with_backup(self, tmp_path: Path) -> None:
        """Test that apply_changes creates backup when requested."""
        test_file = tmp_path / "test.py"
        # Use concatenation to prevent migration tool from modifying
        old_import = "from core" + ".bizlog import BizLogger\n"
        test_file.write_text(old_import)

        file_changes = scan_file(test_file)
        apply_changes(file_changes, backup=True)

        backup_path = test_file.with_suffix(".py.bak")
        assert backup_path.exists()
        assert "core.bizlog" in backup_path.read_text()

    def test_apply_changes_preserves_trailing_newline(self, tmp_path: Path) -> None:
        """Test that apply_changes preserves trailing newline."""
        test_file = tmp_path / "test.py"
        # Use concatenation to prevent migration tool from modifying
        test_file.write_text("from core" + ".bizlog import BizLogger\n")

        file_changes = scan_file(test_file)
        apply_changes(file_changes, backup=False)

        content = test_file.read_text()
        assert content.endswith("\n")


class TestImportMappings:
    """Tests for import mappings configuration."""

    def test_all_mappings_have_valid_format(self) -> None:
        """Test that all mappings have valid import format."""
        for old, new in IMPORT_MAPPINGS.items():
            assert old.startswith(("from ", "import "))
            assert new.startswith(("from ", "import "))

    def test_logging_mappings_exist(self) -> None:
        """Test that logging submodule mappings exist."""
        # Check old paths exist as keys (source of migration)
        assert "from core.bizlog import" in IMPORT_MAPPINGS
        assert "from core.bizlogger_adapter import" in IMPORT_MAPPINGS
        assert "from core.logging_setup import" in IMPORT_MAPPINGS
        assert "from core.logctx import" in IMPORT_MAPPINGS

    def test_http_mappings_exist(self) -> None:
        """Test that http submodule mappings exist."""
        assert "from core.http_clients import" in IMPORT_MAPPINGS
        assert "from core.http_retry import" in IMPORT_MAPPINGS

    def test_cache_mappings_exist(self) -> None:
        """Test that cache submodule mappings exist."""
        assert "from core.persist_cache import" in IMPORT_MAPPINGS
        assert "from core.poster_cache import" in IMPORT_MAPPINGS

    def test_storage_mappings_exist(self) -> None:
        """Test that storage submodule mappings exist."""
        assert "from core.stores import" in IMPORT_MAPPINGS
        assert "from core.fs import" in IMPORT_MAPPINGS
        assert "from core.file_lock import" in IMPORT_MAPPINGS
        assert "from core.env_store import" in IMPORT_MAPPINGS

    def test_plugins_mappings_exist(self) -> None:
        """Test that plugins submodule mappings exist."""
        assert "from core.plugin_api import" in IMPORT_MAPPINGS
        assert "from core.plugin_loader import" in IMPORT_MAPPINGS
        assert "from core.plugin_registry import" in IMPORT_MAPPINGS

    def test_exceptions_mappings_exist(self) -> None:
        """Test that exceptions submodule mappings exist."""
        assert "from core.exception_mapping import" in IMPORT_MAPPINGS
        assert "from core.safe_call import" in IMPORT_MAPPINGS
        assert "from core.safe_context import" in IMPORT_MAPPINGS
        assert "from core.recovery import" in IMPORT_MAPPINGS
