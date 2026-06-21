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
  python -m tools.check_modularity --paths tg_bot/features/share notifier/service/dispatch.py

Environment overrides:
  MODULARITY_MAX_FUNC_LINES=200
  MODULARITY_MAX_FILE_LINES=1500
  MODULARITY_MAX_COMPLEXITY=14
"""

from __future__ import annotations

import argparse
import ast
import os
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional

from core.exceptions import safe_call
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


REPO_ROOT = Path(__file__).resolve().parents[1]

LOCAL_GENERATED_PATH_PARTS = {
    ".codex",
    ".git",
    ".hypothesis",
    ".mypy_cache",
    ".pytest_cache",
    ".pyright",
    ".ruff_cache",
    ".serena",
    ".tmp",
    ".tmp_e2e",
    ".venv",
    ".worktrees",
    "artifacts",
    "build",
    "data",
    "dist",
    "env",
    "node_modules",
    "venv",
    "__pycache__",
}


def _env_int(name: str, default: int) -> int:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        print(f"[modularity] Invalid {name}={raw!r}; expected int", file=sys.stderr)
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = str(os.getenv(name, "")).strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


MAX_FUNC_LINES = _env_int("MODULARITY_MAX_FUNC_LINES", 160)
MAX_FILE_LINES = _env_int("MODULARITY_MAX_FILE_LINES", 1200)
MAX_COMPLEXITY = _env_int("MODULARITY_MAX_COMPLEXITY", 12)
MAX_UNTRACKED_FILES = _env_int("MODULARITY_MAX_UNTRACKED_FILES", 50)


def _run(cmd: list[str], *, cwd: Path = REPO_ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd), text=True, capture_output=True)


def _include_untracked() -> bool:
    return _env_bool("MODULARITY_INCLUDE_UNTRACKED", False)


def _allow_repo_wide_explicit_paths() -> bool:
    return _env_bool("MODULARITY_ALLOW_REPO_WIDE_PATHS", False)


def _git_available() -> bool:
    return (REPO_ROOT / ".git").exists()


def _is_allowed_python_path(path: Path) -> bool:
    if path.suffix != ".py" or not path.exists():
        return False
    try:
        rel_parts = path.relative_to(REPO_ROOT).parts
    except ValueError:
        return False
    return not any(part in LOCAL_GENERATED_PATH_PARTS for part in rel_parts)


def _normalize_python_paths(lines: Iterable[str]) -> list[Path]:
    paths: list[Path] = []
    seen: set[Path] = set()
    for line in lines:
        raw = str(line or "").strip()
        if not raw:
            continue
        p = (REPO_ROOT / raw).resolve()
        if not _is_allowed_python_path(p):
            continue
        if p in seen:
            continue
        seen.add(p)
        paths.append(p)
    return paths


def _resolve_explicit_path(raw_path: Path | str) -> Path:
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = REPO_ROOT / candidate
    return candidate.resolve()


def _explicit_args_include_repo_root(raw_paths: Iterable[Path | str]) -> bool:
    return any(_resolve_explicit_path(raw_path) == REPO_ROOT for raw_path in raw_paths)


def _collect_explicit_python_paths(raw_paths: Iterable[Path | str]) -> list[Path]:
    paths: list[Path] = []
    seen: set[Path] = set()

    for raw_path in raw_paths:
        target = _resolve_explicit_path(raw_path)
        candidates = sorted(target.rglob("*.py")) if target.is_dir() else [target]
        for path in candidates:
            if not _is_allowed_python_path(path) or path in seen:
                continue
            seen.add(path)
            paths.append(path)

    return paths


def _tracked_python_files() -> list[Path]:
    if not _git_available():
        return []
    proc = _run(["git", "ls-files", "*.py"])
    if proc.returncode != 0:
        return []
    return _normalize_python_paths(proc.stdout.splitlines())


def _explicit_paths_cover_tracked_python_snapshot(paths: list[Path]) -> bool:
    tracked = _tracked_python_files()
    if not tracked:
        return False

    tracked_set = set(tracked)
    explicit_set = set(paths)
    return tracked_set.issubset(explicit_set)


def _warn_repo_wide_explicit_paths_downgraded() -> None:
    print(
        "[modularity] Repo-wide --paths input detected; using changed-file discovery instead to avoid historical debt. "
        "Set MODULARITY_ALLOW_REPO_WIDE_PATHS=1 to force a full repository audit.",
        file=sys.stderr,
    )


def _paths_from_explicit_args(raw_paths: Iterable[Path | str]) -> list[Path]:
    raw_path_list = list(raw_paths)
    if not _allow_repo_wide_explicit_paths() and _explicit_args_include_repo_root(raw_path_list):
        _warn_repo_wide_explicit_paths_downgraded()
        return _changed_python_files()

    paths = _collect_explicit_python_paths(raw_path_list)
    if not _allow_repo_wide_explicit_paths() and _explicit_paths_cover_tracked_python_snapshot(paths):
        _warn_repo_wide_explicit_paths_downgraded()
        return _changed_python_files()

    return paths


def _tracked_file_count() -> Optional[int]:
    proc = _run(["git", "ls-files"])
    if proc.returncode != 0:
        return None
    return len([line for line in proc.stdout.splitlines() if line.strip()])


def _worktree_python_files() -> list[Path]:
    candidates: list[Path] = []

    for cmd in (
        ["git", "diff", "--name-only", "--diff-filter=AMCR"],
        ["git", "diff", "--name-only", "--cached", "--diff-filter=AMCR"],
    ):
        proc = _run(cmd)
        if proc.returncode == 0:
            candidates.extend(_normalize_python_paths(proc.stdout.splitlines()))

    untracked_proc = _run(["git", "ls-files", "--others", "--exclude-standard"])
    if untracked_proc.returncode == 0:
        untracked = _normalize_python_paths(untracked_proc.stdout.splitlines())
        tracked_count = _tracked_file_count()
        suspicious_snapshot = tracked_count is not None and tracked_count <= 5 and len(untracked) > MAX_UNTRACKED_FILES
        if suspicious_snapshot:
            if _include_untracked():
                biz.warn_once(
                    "⚠️ modularity 检测发现 Git 基线疑似异常，但已按显式开关继续扫描未跟踪文件。",
                    key=f"check_modularity_untracked_forced:{tracked_count}:{len(untracked)}",
                    tracked_count=tracked_count,
                    untracked_python_files=len(untracked),
                    hint="当前使用 MODULARITY_INCLUDE_UNTRACKED=1 强制纳入未跟踪文件。",
                )
                candidates.extend(untracked)
            else:
                biz.warn_once(
                    "⚠️ modularity 检测跳过大批量未跟踪文件：当前工作区的 Git 基线疑似异常，避免误扫历史债。",
                    key=f"check_modularity_untracked_snapshot:{tracked_count}:{len(untracked)}",
                    tracked_count=tracked_count,
                    untracked_python_files=len(untracked),
                    hint="如需本地强制检查新文件，可设置 MODULARITY_INCLUDE_UNTRACKED=1。",
                )
        else:
            candidates.extend(untracked)

    # Deduplicate while preserving order.
    uniq: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        uniq.append(path)
    return uniq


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
        return _worktree_python_files()

    diff = _run(
        [
            "git",
            "diff",
            "--name-only",
            "--diff-filter=AMCR",
            f"{base}...HEAD",
        ]
    )
    if diff.returncode != 0:
        return _worktree_python_files()

    paths = _normalize_python_paths(diff.stdout.splitlines())
    if paths:
        return paths
    return _worktree_python_files()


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


@safe_call(
    catch=(ImportError, ModuleNotFoundError),
    default=(0, "[modularity] Ruff not installed; skipping complexity check."),
    log_level="debug",
)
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
        "--config",
        f"lint.mccabe.max-complexity={MAX_COMPLEXITY}",
        "--quiet",
        *[str(p.relative_to(REPO_ROOT)) for p in paths],
    ]
    proc = _run(cmd)
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check modularity guardrails on Python files.")
    parser.add_argument(
        "--paths",
        nargs="+",
        metavar="PATH",
        help="Recursively scan the specified files or directories instead of using git diff discovery.",
    )
    return parser.parse_args([] if argv is None else argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    paths = _paths_from_explicit_args(args.paths or []) if args.paths else _changed_python_files()
    if not paths:
        if args.paths:
            return 0
        if _git_available():
            return 0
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
    raise SystemExit(main(sys.argv[1:]))
