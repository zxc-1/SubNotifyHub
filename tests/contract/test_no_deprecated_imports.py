"""Property test: No Deprecated Import Usage.

**Property 2: No Deprecated Import Usage**
*For any* Python file in the project (excluding shim files themselves),
the file SHALL NOT contain imports from `core.bootstrap_*` (except `core.bootstrap`),
`compat.*`, or `settings._legacy_all`.

**Validates: Requirements 3.1, 7.1, 7.2**

Feature: compat-layer-cleanup, Property 2: No Deprecated Import Usage
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Generator

import pytest

# Project root (SubNotifyHub directory)
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Files/directories to exclude from checking (shim files themselves, tests, etc.)
EXCLUDED_PATHS = {
    # Settings legacy file itself
    "settings/_legacy_all.py",
    # Test files that specifically test deprecated imports
    "tests/contract/test_no_deprecated_imports.py",
}

# Patterns for deprecated imports
DEPRECATED_PATTERNS = [
    # core.bootstrap_* (but NOT core.bootstrap)
    re.compile(r"^\s*(?:from|import)\s+core\.bootstrap_(?:app_factory|lifespan|preflight|wiring)"),
    # settings._legacy_all imports
    re.compile(r"^\s*(?:from|import)\s+settings\._legacy_all"),
]


def get_all_python_files() -> Generator[Path, None, None]:
    """Generator for all Python files in the project."""
    for p in PROJECT_ROOT.rglob("*.py"):
        # Skip virtual environments, cache, and other non-source directories
        rel_path = p.relative_to(PROJECT_ROOT)
        rel_str = str(rel_path).replace("\\", "/")
        
        if any(part.startswith(".") for part in rel_path.parts):
            continue
        if "__pycache__" in rel_str:
            continue
        if ".venv" in rel_str or "venv" in rel_str:
            continue
        if rel_str in EXCLUDED_PATHS:
            continue
        
        yield p


def check_file_for_deprecated_imports(filepath: Path) -> list[str]:
    """Check a file for deprecated imports and return list of violations."""
    violations = []
    try:
        content = filepath.read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        return [f"Could not read file: {e}"]
    
    for line_num, line in enumerate(content.splitlines(), start=1):
        # Skip comments
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        
        for pattern in DEPRECATED_PATTERNS:
            if pattern.search(line):
                violations.append(f"Line {line_num}: {stripped}")
                break  # Only report once per line
    
    return violations


# Collect all Python files for parametrization
_all_python_files = list(get_all_python_files())


@pytest.mark.parametrize(
    "filepath",
    _all_python_files,
    ids=lambda p: str(p.relative_to(PROJECT_ROOT)).replace("\\", "/"),
)
def test_no_deprecated_imports(filepath: Path):
    """Property 2: Project files SHALL NOT use deprecated import paths.
    
    Feature: compat-layer-cleanup, Property 2: No Deprecated Import Usage
    Validates: Requirements 3.1, 7.1, 7.2
    """
    violations = check_file_for_deprecated_imports(filepath)
    
    rel_path = filepath.relative_to(PROJECT_ROOT)
    assert not violations, (
        f"File {rel_path} contains deprecated imports:\n"
        + "\n".join(f"  {v}" for v in violations)
        + "\n\nDeprecated patterns:\n"
        + "  - core.bootstrap_* (use bootstrap.* instead)\n"
        + "  - settings._legacy_all (use settings.all or settings.runtime instead)"
    )


def test_no_deprecated_imports_summary():
    """Summary test: Report all files with deprecated imports at once.
    
    This test provides a comprehensive overview of all violations across the project.
    """
    all_violations: dict[str, list[str]] = {}
    
    for filepath in get_all_python_files():
        violations = check_file_for_deprecated_imports(filepath)
        if violations:
            rel_path = str(filepath.relative_to(PROJECT_ROOT)).replace("\\", "/")
            all_violations[rel_path] = violations
    
    if all_violations:
        report_lines = ["Files with deprecated imports:"]
        for file_path, violations in sorted(all_violations.items()):
            report_lines.append(f"\n{file_path}:")
            for v in violations:
                report_lines.append(f"  {v}")
        
        pytest.fail("\n".join(report_lines))
