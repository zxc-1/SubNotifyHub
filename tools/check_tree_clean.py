"""Guardrail: ensure repository tree stays release-clean.

Release packaging should never accidentally include transient files
(pyc/__pycache__/caches). This script checks for those and fails CI.

Usage:
  python -m tools.check_tree_clean

Exit code 2 on violations.
"""

from __future__ import annotations

from core.logging import get_biz_logger
from core.exceptions import safe_call

biz = get_biz_logger(__name__)


import os
import shutil
import sys
from pathlib import Path
from typing import Iterable, List, Tuple


FORBIDDEN_DIRNAMES = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".venv",
    ".idea",
    ".vscode",
}

FORBIDDEN_FILENAMES = {
    ".DS_Store",
}

FORBIDDEN_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".orig",
    ".rej",
}


def _iter_repo_files(repo_root: Path) -> Iterable[Tuple[Path, os.stat_result]]:
    for p in repo_root.rglob("*"):
        # Ignore git metadata
        if ".git" in p.parts:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        yield p, st


@safe_call(catch=(OSError, PermissionError), log_level="debug")
def _safe_rmtree(path: Path) -> None:
    """安全删除目录树。"""
    shutil.rmtree(path, ignore_errors=True)


@safe_call(catch=(OSError, PermissionError), log_level="debug")
def _safe_unlink(path: Path) -> None:
    """安全删除文件。"""
    path.unlink()


def _best_effort_clean_self(repo_root: Path) -> None:
    """Avoid a catch-22: importing tools.* may create tools/__pycache__.

    Running this script without `python -B` would otherwise trip itself.
    """
    _safe_rmtree(repo_root / "tools" / "__pycache__")
    for p in (repo_root / "tools").rglob("*.pyc"):
        _safe_unlink(p)


def main(argv: List[str] | None = None) -> int:
    argv = argv or []
    repo_root = Path(__file__).resolve().parents[1]

    _best_effort_clean_self(repo_root)

    bad: List[str] = []
    for p, _st in _iter_repo_files(repo_root):
        rel = p.relative_to(repo_root)
        if p.is_dir():
            if p.name in FORBIDDEN_DIRNAMES:
                bad.append(str(rel) + "/")
            continue

        if p.name in FORBIDDEN_FILENAMES:
            bad.append(str(rel))
            continue

        suf = p.suffix.lower()
        if suf in FORBIDDEN_SUFFIXES:
            bad.append(str(rel))
            continue

    if bad:
        print("[FAIL] Release tree contains forbidden files/dirs:")
        for item in sorted(bad):
            print("  -", item)
        print("\nFix: remove these generated files and re-run.")
        return 2

    print("[OK] release tree is clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
