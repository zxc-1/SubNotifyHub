from __future__ import annotations

"""Guardrail: keep new code modular (AI-friendly).

This checker is intentionally *progressive*: it focuses on files that are newly added
or modified in the current Git diff, so it can be adopted without refactoring the
entire existing codebase at once.

What it enforces on the *touched* Python files:
1) Function size limit (default 160 lines)
2) File size limit (default 1200 lines)
3) Cyclomatic complexity via Ruff (C90, max-complexity default 12)

Opt-out (discouraged) for a specific function: add "modularity: ignore" on the def line.

Typical usage:
  python -m tools.check_modularity

Environment overrides:
  MODULARITY_MAX_FUNC_LINES=200
  MODULARITY_MAX_FILE_LINES=1500
  MODULARITY_MAX_COMPLEXITY=14
"""

from core.logging import get_biz_logger
from core.exceptions import safe_call

biz = get_biz_logger(__name__)


import ast
import os
import subprocess
import sys
from pathlib import Path
from typing import Iterable


REPO_ROOT = Path(__file__).resolve().parents[1]


def _env_int(name: str, default: int) -> int:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        print(f"[modularity] Invalid {name}={raw!r}; expected int", file=sys.stderr)
        return default


MAX_FUNC_LINES = _env_int("MODULARITY_MAX_FUNC_LINES", 160)
MAX_FILE_LINES = _env_int("MODULARITY_MAX_FILE_LINES", 1200)
MAX_COMPLEXITY = _env_int("MODULARITY_MAX_COMPLEXITY", 12)


def _run(cmd: list[str], *, cwd: Path = REPO_ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd), text=True, capture_output=True)


def _git_available() -> bool:
    return (REPO_ROOT / ".git").exists()


def _changed_python_files() -> list[Path]:
    """Return added/modified python files based on git diff.

    - On PRs in GitHub Actions, uses GITHUB_BASE_REF (requires checkout fetch-depth: 0).
    - On pushes, uses HEAD~1 as base.
    """

    if not _git_available():
        return []

    base_ref = None
    if os.getenv("GITHUB_BASE_REF"):
        base_ref = f"origin/{os.getenv('GITHUB_BASE_REF')}"
    
    # Ensure we have the base ref locally (best-effort; no network in some envs)
    if base_ref:
        _run(["git", "fetch", "--all", "--prune", "--tags"], cwd=REPO_ROOT)
        mb = _run(["git", "merge-base", "HEAD", base_ref], cwd=REPO_ROOT)
        if mb.returncode == 0:
            base = mb.stdout.strip()
        else:
            base = None
    else:
        base = None
        prev = _run(["git", "rev-parse", "HEAD~1"], cwd=REPO_ROOT)
        if prev.returncode == 0:
            base = prev.stdout.strip()

    if not base:
        # Fall back to checking key extension points only.
        return []

    diff = _run([
        "git",
        "diff",
        "--name-only",
        "--diff-filter=AMCR",
        f"{base}...HEAD",
    ])
    if diff.returncode != 0:
        return []
    paths: list[Path] = []
    for line in diff.stdout.splitlines():
        p = (REPO_ROOT / line.strip()).resolve()
        if p.suffix == ".py" and p.exists() and REPO_ROOT in p.parents:
            # Skip vendored/virtualenv-like directories.
            if any(part in {".venv", "venv", "build", "dist"} for part in p.parts):
                continue
            paths.append(p)
    return paths


def _fallback_paths() -> list[Path]:
    """If git diff isn't available, enforce guardrails on likely extension points."""

    candidates: list[Path] = []

    # New features should go here.
    apps_dir = REPO_ROOT / "apps"
    if apps_dir.exists():
        candidates.extend(apps_dir.rglob("*.py"))

    # Keep core entrypoints tidy.
    for rel in [
        "app.py",
        "core/plugin_loader.py",
        "core/plugin_registry.py",
        "notifier/service/dispatch.py",
    ]:
        p = REPO_ROOT / rel
        if p.exists():
            candidates.append(p)

    # Deduplicate
    uniq: list[Path] = []
    seen = set()
    for p in candidates:
        rp = p.resolve()
        if rp not in seen:
            uniq.append(rp)
            seen.add(rp)
    return uniq


def _iter_functions(tree: ast.AST) -> Iterable[ast.AST]:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


def _line_count(path: Path) -> int:
    # Count physical lines (fast, stable).
    try:
        return sum(1 for _ in path.open("r", encoding="utf-8"))
    except UnicodeDecodeError:
        return sum(1 for _ in path.open("r", errors="ignore"))


@safe_call(catch=(IndexError,), default="", log_level="debug")
def _get_line_safe(lines: list[str], index: int) -> str:
    """安全获取指定行。"""
    return lines[index]


def _check_sizes(paths: list[Path]) -> list[str]:
    errors: list[str] = []
    for path in paths:
        total_lines = _line_count(path)
        if total_lines > MAX_FILE_LINES:
            errors.append(
                f"{path.relative_to(REPO_ROOT)}: file too large ({total_lines} lines) > {MAX_FILE_LINES}. "
                "Split into modules (feature package + services/handlers)."
            )

        try:
            src = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            src = path.read_text(errors="ignore")

        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            errors.append(f"{path.relative_to(REPO_ROOT)}: syntax error while checking modularity: {e}")
            continue

        lines = src.splitlines()
        for fn in _iter_functions(tree):
            # end_lineno is available in py3.8+; repo targets 3.12.
            start = getattr(fn, "lineno", None)
            end = getattr(fn, "end_lineno", None)
            if not start or not end:
                continue
            span = end - start + 1
            if span <= MAX_FUNC_LINES:
                continue

            # Allow targeted opt-out: add "modularity: ignore" on the def line.
            def_line = _get_line_safe(lines, start - 1)
            if "modularity: ignore" in def_line:
                continue

            name = getattr(fn, "name", "<lambda>")
            errors.append(
                f"{path.relative_to(REPO_ROOT)}:{start}: function '{name}' too large ({span} lines) > {MAX_FUNC_LINES}. "
                "Extract helpers or move to a feature module; keep the entry handler thin."
            )

    return errors


@safe_call(catch=(ImportError, ModuleNotFoundError), default=(0, "[modularity] Ruff not installed; skipping complexity check."), log_level="debug")
def _check_complexity_with_ruff(paths: list[Path]) -> tuple[int, str]:
    if not paths:
        return 0, ""

    import ruff  # noqa: F401

    # Prefer the local ruff executable.
    cmd = [
        sys.executable,
        "-m",
        "ruff",
        "check",
        "--select",
        "C90",
        "--max-complexity",
        str(MAX_COMPLEXITY),
        "--quiet",
        *[str(p.relative_to(REPO_ROOT)) for p in paths],
    ]
    proc = _run(cmd)
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip()


def main() -> int:
    paths = _changed_python_files()
    if not paths:
        paths = _fallback_paths()

    # Keep it cheap: only check real files.
    paths = [p for p in paths if p.exists() and p.suffix == ".py"]
    if not paths:
        return 0

    size_errors = _check_sizes(paths)
    rc, ruff_out = _check_complexity_with_ruff(paths)

    if not size_errors and rc == 0:
        return 0

    print("\n[modularity] Guardrail failed. Fix by splitting code into modules/plugins/handlers.\n", file=sys.stderr)
    print(
        f"- MAX_FUNC_LINES={MAX_FUNC_LINES}, MAX_FILE_LINES={MAX_FILE_LINES}, MAX_COMPLEXITY={MAX_COMPLEXITY}",
        file=sys.stderr,
    )
    print("- Checked files:", file=sys.stderr)
    for p in paths:
        print(f"  - {p.relative_to(REPO_ROOT)}", file=sys.stderr)

    if size_errors:
        print("\n[modularity] Size violations:", file=sys.stderr)
        for e in size_errors:
            print(f"  - {e}", file=sys.stderr)

    if rc != 0 and ruff_out:
        print("\n[modularity] Ruff complexity violations:", file=sys.stderr)
        print(ruff_out, file=sys.stderr)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
