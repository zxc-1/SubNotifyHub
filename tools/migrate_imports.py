from __future__ import annotations

"""Migration script to update import paths from old core.* to new submodule paths.

This tool scans Python files and updates deprecated import paths to the new
submodule structure. It supports:
- Dry-run mode (default): preview changes without modifying files
- Backup mode: create .bak files before modification
- Rollback: restore from backup files

Usage:
    # Preview changes (dry-run)
    python -m tools.migrate_imports

    # Apply changes with backup
    python -m tools.migrate_imports --apply --backup

    # Rollback from backups
    python -m tools.migrate_imports --rollback

    # Scan specific directories
    python -m tools.migrate_imports --dirs admin api notifier

Environment:
    MIGRATE_IMPORTS_VERBOSE=1  Enable verbose output
"""

import argparse
import ast
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------------------
# Import Mappings: old path -> new path
# ---------------------------------------------------------------------------

# Mapping from old module paths to new submodule paths
# Format: "from core.old_module import" -> "from core.new_submodule import"
IMPORT_MAPPINGS: dict[str, str] = {
    # logging submodule
    "from core.bizlog import": "from core.logging import",
    "from core.bizlogger_adapter import": "from core.logging import",
    "from core.logging_setup import": "from core.logging import",
    "from core.logctx import": "from core.logging import",
    "import core.bizlog": "import core.logging.bizlog",
    "import core.bizlogger_adapter": "import core.logging.bizlogger_adapter",
    "import core.logging_setup": "import core.logging.logging_setup",
    "import core.logctx": "import core.logging.logctx",
    # http submodule
    "from core.http_clients import": "from core.http import",
    "from core.http_retry import": "from core.http import",
    "from core.http_exception_handler import": "from core.http import",
    "import core.http_clients": "import core.http.clients",
    "import core.http_retry": "import core.http.retry",
    "import core.http_exception_handler": "import core.http.exception_handler",
    # cache submodule
    "from core.cache import": "from core.cache import",  # unchanged, but ensure consistency
    "from core.persist_cache import": "from core.cache import",
    "from core.poster_cache import": "from core.cache import",
    "from core.poster_cache_evict import": "from core.cache import",
    "from core.poster_cache_fetch import": "from core.cache import",
    "from core.poster_cache_fs import": "from core.cache import",
    "from core.poster_cache_keys import": "from core.cache import",
    "import core.persist_cache": "import core.cache.persist_cache",
    "import core.poster_cache": "import core.cache.poster_cache",
    # storage submodule
    "from core.stores import": "from core.storage import",
    "from core.fs import": "from core.storage import",
    "from core.file_lock import": "from core.storage import",
    "from core.env_store import": "from core.storage import",
    "import core.stores": "import core.storage.blob_store",
    "import core.fs": "import core.storage.fs",
    "import core.file_lock": "import core.storage.file_lock",
    "import core.env_store": "import core.storage.env_store",
    # plugins submodule
    "from core.plugin_api import": "from core.plugins import",
    "from core.plugin_loader import": "from core.plugins import",
    "from core.plugin_registry import": "from core.plugins import",
    "import core.plugin_api": "import core.plugins.api",
    "import core.plugin_loader": "import core.plugins.loader",
    "import core.plugin_registry": "import core.plugins.registry",
    # exceptions submodule
    "from core.exceptions import": "from core.exceptions import",  # unchanged
    "from core.exception_mapping import": "from core.exceptions import",
    "from core.exception_metrics import": "from core.exceptions import",
    "from core.safe_call import": "from core.exceptions import",
    "from core.safe_context import": "from core.exceptions import",
    "from core.recovery import": "from core.exceptions import",
    "from core.db_exception_handler import": "from core.exceptions import",
    "import core.exception_mapping": "import core.exceptions.mapping",
    "import core.exception_metrics": "import core.exceptions.metrics",
    "import core.safe_call": "import core.exceptions.safe_call",
    "import core.safe_context": "import core.exceptions.safe_context",
    "import core.recovery": "import core.exceptions.recovery",
    "import core.db_exception_handler": "import core.exceptions.db_handler",
}

# Directories to skip during scanning
SKIP_DIRS = {
    ".venv",
    "venv",
    "__pycache__",
    ".git",
    "static",
    "tests/snapshots",
    ".hypothesis",
    ".pytest_cache",
    ".kiro",
    "build",
    "dist",
}

# Directories containing compatibility shims (should not be migrated)
COMPAT_DIRS = {"core/logging", "core/http", "core/cache", "core/storage", "core/plugins", "core/exceptions", "compat"}

# Files to skip (including this migration script itself and its tests)
SKIP_FILES = {"tools/migrate_imports.py", "tests/unit/test_migrate_imports.py"}


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------


@dataclass
class ImportChange:
    """Represents a single import change in a file."""

    line_number: int
    old_line: str
    new_line: str


@dataclass
class FileChanges:
    """Represents all changes for a single file."""

    path: Path
    changes: list[ImportChange] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return len(self.changes) > 0


@dataclass
class MigrationResult:
    """Result of a migration run."""

    files_scanned: int = 0
    files_with_changes: int = 0
    total_changes: int = 0
    files_modified: int = 0
    files_backed_up: int = 0
    errors: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Core Functions
# ---------------------------------------------------------------------------


def _verbose() -> bool:
    """Check if verbose mode is enabled."""
    return os.getenv("MIGRATE_IMPORTS_VERBOSE", "").strip() in ("1", "true", "yes")


def _is_compat_path(path: Path) -> bool:
    """Check if path is within a compatibility shim directory."""
    rel = path.relative_to(REPO_ROOT).as_posix()
    return any(rel.startswith(d) for d in COMPAT_DIRS)


def _should_skip(path: Path) -> bool:
    """Check if path should be skipped."""
    rel = path.relative_to(REPO_ROOT).as_posix()
    # Skip directories
    if any(rel.startswith(d) or f"/{d}/" in rel for d in SKIP_DIRS):
        return True
    # Skip specific files
    if rel in SKIP_FILES:
        return True
    return False


def iter_python_files(directories: list[str] | None = None) -> Iterable[Path]:
    """Iterate over Python files in the repository.

    Args:
        directories: Optional list of directories to scan. If None, scans entire repo.

    Yields:
        Path objects for each Python file.
    """
    if directories:
        roots = [REPO_ROOT / d for d in directories]
    else:
        roots = [REPO_ROOT]

    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*.py"):
            if _should_skip(p):
                continue
            if _is_compat_path(p):
                continue
            yield p


def scan_file(path: Path) -> FileChanges:
    """Scan a single file for import changes.

    Args:
        path: Path to the Python file.

    Returns:
        FileChanges object with detected changes.
    """
    result = FileChanges(path=path)

    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        content = path.read_text(errors="ignore")

    lines = content.splitlines()

    for i, line in enumerate(lines):
        stripped = line.strip()

        # Skip comments and empty lines
        if not stripped or stripped.startswith("#"):
            continue

        # Check each mapping
        for old_pattern, new_pattern in IMPORT_MAPPINGS.items():
            if old_pattern in line:
                # Skip if old and new are the same (no change needed)
                if old_pattern == new_pattern:
                    continue

                new_line = line.replace(old_pattern, new_pattern)

                # Only add if the line actually changed
                if new_line != line:
                    result.changes.append(
                        ImportChange(
                            line_number=i + 1,
                            old_line=line,
                            new_line=new_line,
                        )
                    )
                break  # Only one mapping per line

    return result


def scan_all_files(directories: list[str] | None = None) -> tuple[list[FileChanges], MigrationResult]:
    """Scan all Python files for import changes.

    Args:
        directories: Optional list of directories to scan.

    Returns:
        Tuple of (list of FileChanges, MigrationResult).
    """
    result = MigrationResult()
    all_changes: list[FileChanges] = []

    for path in iter_python_files(directories):
        result.files_scanned += 1

        try:
            file_changes = scan_file(path)
            if file_changes.has_changes:
                all_changes.append(file_changes)
                result.files_with_changes += 1
                result.total_changes += len(file_changes.changes)
        except Exception as e:
            result.errors.append(f"{path}: {e}")

    return all_changes, result


def create_backup(path: Path) -> Path:
    """Create a backup of a file.

    Args:
        path: Path to the file to backup.

    Returns:
        Path to the backup file.
    """
    backup_path = path.with_suffix(path.suffix + ".bak")
    shutil.copy2(path, backup_path)
    return backup_path


def restore_from_backup(path: Path) -> bool:
    """Restore a file from its backup.

    Args:
        path: Path to the file to restore.

    Returns:
        True if restored successfully, False otherwise.
    """
    backup_path = path.with_suffix(path.suffix + ".bak")
    if not backup_path.exists():
        return False
    shutil.copy2(backup_path, path)
    return True


def apply_changes(file_changes: FileChanges, backup: bool = True) -> bool:
    """Apply changes to a file.

    Args:
        file_changes: FileChanges object with changes to apply.
        backup: Whether to create a backup before modifying.

    Returns:
        True if changes were applied successfully.
    """
    path = file_changes.path

    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        content = path.read_text(errors="ignore")

    lines = content.splitlines()

    # Apply changes (in reverse order to preserve line numbers)
    for change in sorted(file_changes.changes, key=lambda c: c.line_number, reverse=True):
        idx = change.line_number - 1
        if 0 <= idx < len(lines):
            lines[idx] = change.new_line

    new_content = "\n".join(lines)
    if content.endswith("\n"):
        new_content += "\n"

    if backup:
        create_backup(path)

    path.write_text(new_content, encoding="utf-8")
    return True


def rollback_all(directories: list[str] | None = None) -> tuple[int, int]:
    """Rollback all files from backups.

    Args:
        directories: Optional list of directories to scan.

    Returns:
        Tuple of (files_restored, files_failed).
    """
    restored = 0
    failed = 0

    for path in iter_python_files(directories):
        backup_path = path.with_suffix(path.suffix + ".bak")
        if backup_path.exists():
            if restore_from_backup(path):
                backup_path.unlink()  # Remove backup after restore
                restored += 1
            else:
                failed += 1

    return restored, failed


def cleanup_backups(directories: list[str] | None = None) -> int:
    """Remove all backup files.

    Args:
        directories: Optional list of directories to scan.

    Returns:
        Number of backup files removed.
    """
    removed = 0

    for path in iter_python_files(directories):
        backup_path = path.with_suffix(path.suffix + ".bak")
        if backup_path.exists():
            backup_path.unlink()
            removed += 1

    return removed


# ---------------------------------------------------------------------------
# Output Functions
# ---------------------------------------------------------------------------


def print_changes(all_changes: list[FileChanges], verbose: bool = False) -> None:
    """Print detected changes to stdout.

    Args:
        all_changes: List of FileChanges objects.
        verbose: Whether to show detailed line changes.
    """
    if not all_changes:
        print("No import changes detected.")
        return

    print(f"\nDetected {sum(len(fc.changes) for fc in all_changes)} changes in {len(all_changes)} files:\n")

    for fc in all_changes:
        rel_path = fc.path.relative_to(REPO_ROOT)
        print(f"  {rel_path} ({len(fc.changes)} changes)")

        if verbose:
            for change in fc.changes:
                print(f"    Line {change.line_number}:")
                print(f"      - {change.old_line.strip()}")
                print(f"      + {change.new_line.strip()}")


def print_result(result: MigrationResult, dry_run: bool = True) -> None:
    """Print migration result summary.

    Args:
        result: MigrationResult object.
        dry_run: Whether this was a dry-run.
    """
    print("\n" + "=" * 60)
    if dry_run:
        print("DRY RUN - No files were modified")
    else:
        print("MIGRATION COMPLETE")
    print("=" * 60)
    print(f"  Files scanned:      {result.files_scanned}")
    print(f"  Files with changes: {result.files_with_changes}")
    print(f"  Total changes:      {result.total_changes}")

    if not dry_run:
        print(f"  Files modified:     {result.files_modified}")
        print(f"  Files backed up:    {result.files_backed_up}")

    if result.errors:
        print(f"\n  Errors ({len(result.errors)}):")
        for err in result.errors:
            print(f"    - {err}")


# ---------------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Migrate import paths from old core.* to new submodule paths.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Preview changes (dry-run)
  python -m tools.migrate_imports

  # Apply changes with backup
  python -m tools.migrate_imports --apply --backup

  # Rollback from backups
  python -m tools.migrate_imports --rollback

  # Scan specific directories
  python -m tools.migrate_imports --dirs admin api notifier

  # Clean up backup files
  python -m tools.migrate_imports --cleanup
        """,
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply changes (default is dry-run)",
    )
    parser.add_argument(
        "--backup",
        action="store_true",
        help="Create .bak files before modifying (only with --apply)",
    )
    parser.add_argument(
        "--rollback",
        action="store_true",
        help="Restore files from .bak backups",
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="Remove all .bak backup files",
    )
    parser.add_argument(
        "--dirs",
        nargs="+",
        metavar="DIR",
        help="Directories to scan (default: entire repo)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show detailed line changes",
    )

    args = parser.parse_args()

    # Handle rollback
    if args.rollback:
        print("Rolling back from backups...")
        restored, failed = rollback_all(args.dirs)
        print(f"  Restored: {restored} files")
        if failed:
            print(f"  Failed:   {failed} files")
            return 1
        return 0

    # Handle cleanup
    if args.cleanup:
        print("Cleaning up backup files...")
        removed = cleanup_backups(args.dirs)
        print(f"  Removed: {removed} backup files")
        return 0

    # Scan for changes
    verbose = args.verbose or _verbose()
    print("Scanning for import changes...")
    all_changes, result = scan_all_files(args.dirs)

    # Print detected changes
    print_changes(all_changes, verbose=verbose)

    # Apply changes if requested
    if args.apply and all_changes:
        print("\nApplying changes...")
        for fc in all_changes:
            try:
                if apply_changes(fc, backup=args.backup):
                    result.files_modified += 1
                    if args.backup:
                        result.files_backed_up += 1
            except Exception as e:
                result.errors.append(f"{fc.path}: {e}")

    # Print summary
    print_result(result, dry_run=not args.apply)

    # Return non-zero if there were errors
    if result.errors:
        return 1

    # Return non-zero if changes detected but not applied (for CI use)
    if not args.apply and result.files_with_changes > 0:
        print("\nRun with --apply to apply changes.")
        return 0  # Don't fail in dry-run mode

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
