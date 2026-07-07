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
import os
import shutil
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

RELEASE_SURFACE_MODE = "release-surface"
WORKTREE_HYGIENE_MODE = "worktree-hygiene"
TRANSIENTS_MODE = "transients"
VALID_MODES = (RELEASE_SURFACE_MODE, WORKTREE_HYGIENE_MODE, TRANSIENTS_MODE)

GIT_LOCAL_ENV_VARS = {
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_CONFIG",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_OBJECT_DIRECTORY",
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_IMPLICIT_WORK_TREE",
    "GIT_GRAFT_FILE",
    "GIT_INDEX_FILE",
    "GIT_NO_REPLACE_OBJECTS",
    "GIT_REPLACE_REF_BASE",
    "GIT_PREFIX",
    "GIT_SHALLOW_FILE",
    "GIT_COMMON_DIR",
}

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

FORBIDDEN_ROOT_FILENAMES = {
    "pnpm-lock.yaml",
}

FORBIDDEN_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".orig",
    ".rej",
}

CLEANABLE_SUFFIXES = {
    ".pyc",
    ".pyo",
}

GENERATED_DIRS = (
    Path("frontend/dist"),
    Path("frontend/coverage"),
    Path("frontend/test-results"),
    Path("frontend/playwright-report"),
    Path(".tmp"),
    Path(".playwright-mcp"),
    Path("artifacts/local-ci"),
)

GENERATED_FILE_GLOBS = ("artifacts/junit-*.xml",)


@dataclass
class TreeCleanResult:
    bad: list[str]


def _iter_repo_paths(repo_root: Path) -> Iterable[Path]:
    for path in repo_root.rglob("*"):
        if ".git" in path.parts:
            continue
        yield path


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    for name in GIT_LOCAL_ENV_VARS:
        env.pop(name, None)
    return env


def _tracked_files(repo_root: Path) -> list[Path]:
    try:
        completed = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=repo_root,
            check=True,
            capture_output=True,
            env=_git_env(),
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
    if len(parts) == 1 and rel.name in FORBIDDEN_ROOT_FILENAMES:
        bad.add(str(rel))
        return

    for index, part in enumerate(parts[:-1]):
        if part not in FORBIDDEN_DIRNAMES:
            continue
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


def _scan_transients(repo_root: Path) -> TreeCleanResult:
    bad: set[str] = set()
    for path in _iter_repo_paths(repo_root):
        if ".venv" in path.parts:
            continue
        rel = path.relative_to(repo_root)
        if path.is_dir():
            if path.name in {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".hypothesis", ".tmp_e2e"}:
                bad.add(f"{rel}/")
            continue
        if len(rel.parts) == 1 and rel.name in FORBIDDEN_ROOT_FILENAMES:
            bad.add(str(rel))
            continue
        if path.name in FORBIDDEN_FILENAMES or path.suffix.lower() in FORBIDDEN_SUFFIXES:
            bad.add(str(rel))
    return TreeCleanResult(bad=sorted(bad))


def scan(repo_root: Path, *, mode: str) -> TreeCleanResult:
    if mode == RELEASE_SURFACE_MODE:
        return _scan_release_surface(repo_root)
    if mode == WORKTREE_HYGIENE_MODE:
        return _scan_worktree_hygiene(repo_root)
    if mode == TRANSIENTS_MODE:
        return _scan_transients(repo_root)
    raise ValueError(f"Unsupported tree clean mode: {mode}")


def _safe_rmtree(path: Path) -> None:
    """安全删除目录树。"""
    try:
        shutil.rmtree(path, ignore_errors=True)
    except (OSError, PermissionError):
        pass


def _safe_unlink(path: Path) -> None:
    """安全删除文件。"""
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except (OSError, PermissionError):
        pass


def _best_effort_clean_self(repo_root: Path) -> None:
    """Avoid a catch-22: importing tools.* may create tools/__pycache__.

    Running this script without `python -B` would otherwise trip itself.
    """
    _safe_rmtree(repo_root / "tools" / "__pycache__")
    for path in (repo_root / "tools").rglob("*.pyc"):
        _safe_unlink(path)


def clean_transients(repo_root: Path) -> None:
    """Remove local generated files that tests and linters commonly create."""
    for rel in GENERATED_DIRS:
        _safe_rmtree(repo_root / rel)

    for pattern in GENERATED_FILE_GLOBS:
        for path in repo_root.glob(pattern):
            if path.is_file():
                _safe_unlink(path)

    for dname in ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".hypothesis", ".tmp_e2e"):
        for path in repo_root.rglob(dname):
            if ".git" in path.parts or ".venv" in path.parts:
                continue
            _safe_rmtree(path)

    for filename in FORBIDDEN_ROOT_FILENAMES:
        _safe_unlink(repo_root / filename)

    for path in repo_root.rglob("*"):
        if ".git" in path.parts or ".venv" in path.parts:
            continue
        if path.is_file() and (path.name == ".DS_Store" or path.suffix.lower() in CLEANABLE_SUFFIXES):
            _safe_unlink(path)


def _with_no_bytecode_default() -> None:
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Check repository tree cleanliness.")
    parser.add_argument("--mode", choices=VALID_MODES, default=RELEASE_SURFACE_MODE)
    parser.add_argument("--fix", action="store_true", help="Remove transient files before checking.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv or [])
    repo_root = Path(__file__).resolve().parents[1]

    _with_no_bytecode_default()
    if args.fix:
        clean_transients(repo_root)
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
