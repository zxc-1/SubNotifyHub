"""Guardrail: ensure repository tree stays release-clean.

Release packaging should never accidentally include transient files
(pyc/__pycache__/caches). This script checks for those and fails CI.

Usage:
  python -m tools.check_tree_clean
  python -m tools.check_tree_clean --mode worktree-hygiene

Exit code 2 on violations.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List

from core.exceptions import safe_call
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


RELEASE_SURFACE_MODE = "release-surface"
WORKTREE_HYGIENE_MODE = "worktree-hygiene"
VALID_MODES = (RELEASE_SURFACE_MODE, WORKTREE_HYGIENE_MODE)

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


@dataclass(slots=True)
class TreeCleanResult:
    bad: list[str]


def _iter_repo_paths(repo_root: Path) -> Iterable[Path]:
    for path in repo_root.rglob("*"):
        if ".git" in path.parts:
            continue
        yield path


def _tracked_files(repo_root: Path) -> list[Path]:
    try:
        completed = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=repo_root,
            check=True,
            capture_output=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return [path for path in _iter_repo_paths(repo_root) if path.is_file()]

    tracked: list[Path] = []
    for raw in completed.stdout.decode("utf-8", errors="ignore").split("\x00"):
        if not raw:
            continue
        path = repo_root / raw
        if path.exists() and path.is_file():
            tracked.append(path)
    return tracked


def _record_forbidden_path(bad: set[str], rel: Path, *, include_local_dirs: bool) -> None:
    parts = rel.parts
    for index, part in enumerate(parts[:-1]):
        if part not in FORBIDDEN_DIRNAMES:
            continue
        if include_local_dirs or part not in {".venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}:
            bad.add(str(Path(*parts[: index + 1])) + "/")

    if rel.name in FORBIDDEN_FILENAMES:
        bad.add(str(rel))
        return

    if rel.suffix.lower() in FORBIDDEN_SUFFIXES:
        bad.add(str(rel))


def _scan_release_surface(repo_root: Path) -> TreeCleanResult:
    bad: set[str] = set()
    for path in _tracked_files(repo_root):
        _record_forbidden_path(bad, path.relative_to(repo_root), include_local_dirs=False)
    return TreeCleanResult(bad=sorted(bad))


def _scan_worktree_hygiene(repo_root: Path) -> TreeCleanResult:
    bad: set[str] = set()
    for path in _iter_repo_paths(repo_root):
        rel = path.relative_to(repo_root)
        if path.is_dir():
            if path.name in FORBIDDEN_DIRNAMES:
                bad.add(f"{rel}/")
            continue
        _record_forbidden_path(bad, rel, include_local_dirs=True)
    return TreeCleanResult(bad=sorted(bad))


def scan(repo_root: Path, *, mode: str) -> TreeCleanResult:
    if mode == RELEASE_SURFACE_MODE:
        return _scan_release_surface(repo_root)
    if mode == WORKTREE_HYGIENE_MODE:
        return _scan_worktree_hygiene(repo_root)
    raise ValueError(f"Unsupported tree clean mode: {mode}")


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
    for path in (repo_root / "tools").rglob("*.pyc"):
        _safe_unlink(path)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Check repository tree cleanliness.")
    parser.add_argument("--mode", choices=VALID_MODES, default=RELEASE_SURFACE_MODE)
    return parser


def main(argv: List[str] | None = None) -> int:
    args = _build_parser().parse_args(argv or [])
    repo_root = Path(__file__).resolve().parents[1]

    _best_effort_clean_self(repo_root)

    result = scan(repo_root, mode=args.mode)
    if result.bad:
        print(f"[FAIL] {args.mode} contains forbidden files/dirs:")
        for item in result.bad:
            print("  -", item)
        print("\nFix: remove these generated files and re-run.")
        return 2

    print(f"[OK] {args.mode} is clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
