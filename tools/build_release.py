"""Build a clean source tarball for releases (with guardrails).

Run:
  python -m tools.build_release --out dist

It will create:
  dist/emby_notifier_tg_bot_v<version>_nopyc.tar.gz

The output tarball excludes:
  - __pycache__/ and *.pyc
  - common local caches (.pytest_cache, .mypy_cache, ...)
  - build/dist/.venv/.git

This script performs lightweight checks without generating bytecode files.
"""

from __future__ import annotations

import argparse
import shutil
import tarfile
from pathlib import Path
from typing import Iterable

from core.exceptions import safe_call
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


FORBIDDEN_DIRNAMES = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".idea",
    ".vscode",
    "dist",
    "build",
    ".venv",
    ".git",
}

FORBIDDEN_FILENAMES = {".DS_Store"}
FORBIDDEN_SUFFIXES = {".pyc", ".pyo"}


def _iter_paths(repo_root: Path) -> Iterable[Path]:
    for p in repo_root.rglob("*"):
        yield p


def _should_skip(p: Path) -> bool:
    if any(part in FORBIDDEN_DIRNAMES for part in p.parts):
        return True
    if p.suffix.lower() in FORBIDDEN_SUFFIXES:
        return True
    if p.name in FORBIDDEN_FILENAMES:
        return True
    return False


def _read_version(repo_root: Path) -> str:
    ver_file = repo_root / "core" / "version.py"
    txt = ver_file.read_text(encoding="utf-8")
    for line in txt.splitlines():
        line = line.strip()
        if line.startswith("__version__") and "=" in line:
            _, rhs = line.split("=", 1)
            return rhs.strip().strip("\"'")
    raise RuntimeError("cannot parse __version__ from core/version.py")


def _check_syntax(repo_root: Path) -> None:
    for py in repo_root.rglob("*.py"):
        if "__pycache__" in py.parts or ".venv" in py.parts or ".git" in py.parts:
            continue
        try:
            src = py.read_text(encoding="utf-8", errors="ignore")
            compile(src, str(py), "exec")
        except SyntaxError as e:
            print(f"[FAIL] SyntaxError in {py}: {e}")
            raise SystemExit(2) from e


@safe_call(catch=(OSError, PermissionError), log_level="debug")
def _safe_rmtree(path: Path) -> None:
    """安全删除目录树。"""
    shutil.rmtree(path, ignore_errors=True)


@safe_call(catch=(OSError, PermissionError), log_level="debug")
def _safe_unlink(path: Path) -> None:
    """安全删除文件。"""
    path.unlink()


def _cleanup_transients(repo_root: Path) -> None:
    # Remove any bytecode/caches created during checks.
    for dname in ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"):
        for d in repo_root.rglob(dname):
            _safe_rmtree(d)
    for suf in (".pyc", ".pyo"):
        for f in repo_root.rglob(f"*{suf}"):
            _safe_unlink(f)


def _assert_tree_clean(repo_root: Path) -> None:
    bad = []
    for p in _iter_paths(repo_root):
        if ".git" in p.parts:
            continue
        if p.is_dir() and p.name in FORBIDDEN_DIRNAMES:
            bad.append(str(p.relative_to(repo_root)) + "/")
            continue
        if p.is_file():
            if p.name in FORBIDDEN_FILENAMES:
                bad.append(str(p.relative_to(repo_root)))
                continue
            if p.suffix.lower() in FORBIDDEN_SUFFIXES:
                bad.append(str(p.relative_to(repo_root)))
                continue
    if bad:
        print("[FAIL] Tree is not clean:")
        for x in sorted(bad)[:200]:
            print("  -", x)
        raise SystemExit(2)


def _run_checks(repo_root: Path) -> None:
    _check_syntax(repo_root)

    from tools.prepack_check import main as _prepack_check

    rc = int(_prepack_check([]) or 0)
    if rc != 0:
        raise SystemExit(rc)

    # Run other guardrails (these may import modules; we'll cleanup afterwards).
    from tools.check_config_access import main as _check_config_access
    from tools.check_layering import main as _check_layering
    from tools.check_settings_access import main as _check_settings_access

    for fn in (_check_layering,):
        rc = int(fn([]) or 0)
        if rc != 0:
            raise SystemExit(rc)

    for fn in (_check_config_access, _check_settings_access):
        rc = int(fn() or 0)
        if rc != 0:
            raise SystemExit(rc)

    _cleanup_transients(repo_root)
    _assert_tree_clean(repo_root)


def build_tarball(repo_root: Path, out_dir: Path, *, run_checks: bool = True) -> Path:
    version = _read_version(repo_root)
    # IMPORTANT: run guardrails BEFORE creating the output directory.
    # `dist/` is a forbidden transient directory and should not cause the
    # cleanliness check to fail.
    if run_checks:
        _run_checks(repo_root)

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"emby_notifier_tg_bot_v{version}_nopyc.tar.gz"

    top = f"emby_notifier_tg_bot_v{version}"

    with tarfile.open(out_path, "w:gz") as tf:
        for p in _iter_paths(repo_root):
            if _should_skip(p):
                continue
            rel = p.relative_to(repo_root)
            arcname = str(Path(top) / rel)
            tf.add(p, arcname=arcname, recursive=False)

    return out_path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build clean release tarball")
    ap.add_argument("--out", default="dist", help="output directory")
    ap.add_argument("--no-checks", action="store_true", help="skip preflight checks")
    args = ap.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[1]
    out_path = build_tarball(repo_root, Path(args.out), run_checks=not args.no_checks)
    print(str(out_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
