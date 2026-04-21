from __future__ import annotations

from pathlib import Path


def test_test_helpers_modules_exist() -> None:
    project_root = Path(__file__).resolve().parents[2]

    assert (project_root / "tests" / "helpers" / "log_assertions.py").exists()
    assert (project_root / "tests" / "helpers" / "share_resolver_builders.py").exists()
