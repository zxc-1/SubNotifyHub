"""Property test: Bootstrap Module Independence.

**Property 3: Bootstrap Module Independence**
*For any* Python file in the `bootstrap/` directory, the file SHALL NOT import
from `core.bootstrap_*` shim files.

**Validates: Requirements 4.1, 4.4**

Feature: compat-layer-cleanup, Property 3: Bootstrap Module Independence
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

# Get all Python files in the bootstrap directory
BOOTSTRAP_DIR = Path(__file__).resolve().parents[2] / "bootstrap"


def get_bootstrap_python_files():
    """Generator for all Python files in bootstrap directory."""
    if not BOOTSTRAP_DIR.exists():
        return
    for p in BOOTSTRAP_DIR.glob("*.py"):
        if p.is_file():
            yield p


# Pattern to match imports from core.bootstrap_* (but not core.bootstrap itself)
DEPRECATED_IMPORT_PATTERN = re.compile(
    r"^\s*(?:from|import)\s+core\.bootstrap_(?:app_factory|lifespan|preflight|wiring)"
)


@pytest.mark.parametrize("filepath", list(get_bootstrap_python_files()), ids=lambda p: p.name)
def test_bootstrap_module_independence(filepath: Path):
    """Property 3: Bootstrap modules SHALL NOT import from core.bootstrap_* shims.
    
    Feature: compat-layer-cleanup, Property 3: Bootstrap Module Independence
    Validates: Requirements 4.1, 4.4
    """
    content = filepath.read_text(encoding="utf-8", errors="ignore")
    
    violations = []
    for line_num, line in enumerate(content.splitlines(), start=1):
        # Skip comments
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        
        if DEPRECATED_IMPORT_PATTERN.search(line):
            violations.append(f"Line {line_num}: {line.strip()}")
    
    assert not violations, (
        f"File {filepath.name} contains deprecated imports from core.bootstrap_*:\n"
        + "\n".join(violations)
    )
