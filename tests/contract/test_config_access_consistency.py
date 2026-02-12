"""Property test: Config Access Consistency.

**Property 1: Config Access Consistency**
*For any* Python file in the project (excluding allowlisted files), if the file
accesses a Settings key, it SHALL use `get_settings()` and NOT `os.getenv()` directly.

**Validates: Requirements 2.1, 2.2, 2.3**

Feature: config-cleanup, Property 1: Config Access Consistency
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Set

import pytest


def get_project_root() -> Path:
    """Get the SubNotifyHub project root directory."""
    # tests/contract/test_config_access_consistency.py -> SubNotifyHub
    return Path(__file__).resolve().parents[2]


def get_settings_keys() -> Set[str]:
    """Extract all field names from Settings class (uppercase attrs)."""
    from settings.all import Settings
    return set(Settings.model_fields.keys())


def get_scan_directories() -> list[str]:
    """Directories to scan for config access violations."""
    return [
        "admin",
        "api",
        "core",
        "forward_bridge",
        "integrations",
        "notifier",
        "ports",
        "tg_bot",
    ]


# Files/modules allowed to use os.getenv (process/runtime/diagnostics only)
GETENV_ALLOWLIST: Set[str] = {
    "api/debug.py",
    "core/version.py",
    "core/env_store.py",
    "core/env_utils.py",
    "core/runtime_env.py",
    "core/logging_setup.py",
    "core/poster_cache.py",
    "core/services/poster_cache_evict.py",
    "notifier/settings/all.py",
    # Infrastructure modules that need direct env access
    "core/legacy_migrations.py",
    "core/cache/poster_cache.py",
    "core/db/pool_config.py",
    "core/logging/bizlog.py",
    "core/logging/logging_setup.py",
}

# Also allow any core/bootstrap_*.py modules
GETENV_ALLOWLIST_PREFIXES: tuple[str, ...] = (
    "core/bootstrap_",
)

# Files allowed to use dotenv loaders
DOTENV_ALLOWLIST: Set[str] = {
    "notifier/config.py",
    "notifier/settings/all.py",
    "api/debug.py",
    "core/fs.py",
}

# Regex patterns
GETENV_ANY_PAT = re.compile(r"\bos\.getenv\s*\(", re.M)
GETENV_KEY_PAT = re.compile(r"os\.getenv\(\s*([\"\'])([A-Z][A-Z0-9_]+)\1", re.M)
DOTENV_PAT = re.compile(r"\b(load_dotenv|dotenv_values)\s*\(", re.M)


def iter_python_files() -> Iterable[Path]:
    """Iterate over all Python files in scan directories."""
    root = get_project_root()
    for d in get_scan_directories():
        p = root / d
        if not p.exists():
            continue
        for f in p.rglob("*.py"):
            if "__pycache__" in f.parts:
                continue
            yield f


def is_allowlisted_for_getenv(rel_path: str) -> bool:
    """Check if a file is allowlisted for os.getenv usage."""
    if rel_path in GETENV_ALLOWLIST:
        return True
    if rel_path.startswith(GETENV_ALLOWLIST_PREFIXES):
        return True
    return False


class TestConfigAccessConsistency:
    """Property 1: Config access SHALL use get_settings() not os.getenv()."""

    @pytest.fixture(scope="class")
    def settings_keys(self) -> Set[str]:
        """Get all Settings field names."""
        return get_settings_keys()

    @pytest.fixture(scope="class")
    def python_files(self) -> list[tuple[Path, str]]:
        """Get all Python files with their relative paths."""
        root = get_project_root()
        return [
            (f, str(f.relative_to(root)).replace("\\", "/"))
            for f in iter_python_files()
        ]

    def test_no_direct_getenv_for_settings_keys(self, settings_keys: Set[str], python_files: list[tuple[Path, str]]):
        """Files SHALL NOT use os.getenv() for keys that exist in Settings.

        Feature: config-cleanup, Property 1: Config Access Consistency
        Validates: Requirements 2.1, 2.2, 2.3
        """
        violations = []

        for filepath, rel_path in python_files:
            # Skip allowlisted files
            if rel_path in GETENV_ALLOWLIST:
                continue

            try:
                content = filepath.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue

            # Check for os.getenv("<SETTING_KEY>") where key exists in Settings
            for match in GETENV_KEY_PAT.finditer(content):
                key = match.group(2)
                if key in settings_keys:
                    violations.append(
                        f"{rel_path}: forbidden os.getenv for Settings key: {key}"
                    )

        assert not violations, (
            f"Config access violations found:\n"
            + "\n".join(f"  - {v}" for v in violations)
        )

    def test_no_getenv_outside_allowlist(self, python_files: list[tuple[Path, str]]):
        """Files outside allowlist SHALL NOT use os.getenv() directly.

        Feature: config-cleanup, Property 1: Config Access Consistency
        Validates: Requirements 2.1, 2.2, 2.3
        """
        violations = []

        for filepath, rel_path in python_files:
            # Skip allowlisted files
            if is_allowlisted_for_getenv(rel_path):
                continue

            try:
                content = filepath.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue

            # Check for any os.getenv usage
            match = GETENV_ANY_PAT.search(content)
            if match:
                violations.append(
                    f"{rel_path}: forbidden os.getenv usage (use get_settings() or runtime helpers)"
                )

        assert not violations, (
            f"Config access violations found:\n"
            + "\n".join(f"  - {v}" for v in violations)
        )

    def test_no_dotenv_outside_allowlist(self, python_files: list[tuple[Path, str]]):
        """Files outside allowlist SHALL NOT use dotenv loaders.

        Feature: config-cleanup, Property 1: Config Access Consistency
        Validates: Requirements 2.1, 2.2, 2.3
        """
        violations = []

        for filepath, rel_path in python_files:
            # Skip allowlisted files
            if rel_path in DOTENV_ALLOWLIST:
                continue

            try:
                content = filepath.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue

            # Check for dotenv loader usage
            match = DOTENV_PAT.search(content)
            if match:
                violations.append(
                    f"{rel_path}: forbidden dotenv loader usage: {match.group(1)}(...)"
                )

        assert not violations, (
            f"Dotenv loader violations found:\n"
            + "\n".join(f"  - {v}" for v in violations)
        )

    def test_check_config_access_tool_passes(self):
        """The check_config_access.py guardrail tool SHALL pass.

        Feature: config-cleanup, Property 1: Config Access Consistency
        Validates: Requirements 2.4, 6.4
        """
        import subprocess
        import sys

        root = get_project_root()
        result = subprocess.run(
            [sys.executable, "-m", "tools.check_config_access"],
            capture_output=True,
            text=True,
            cwd=str(root),
        )

        assert result.returncode == 0, (
            f"check_config_access.py failed with exit code {result.returncode}:\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )
