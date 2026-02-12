"""Guardrail: forbid module-level asyncio primitives bound to a specific event loop.

Why:
    Creating asyncio primitives (Lock/Event/Queue/Semaphore/Future/Task, etc.) at
    import time can bind them to an event loop that differs from the loop the app
    later runs on. This can cause hard-to-reproduce production crashes like:
        RuntimeError: <...> is bound to a different event loop

This check scans Python files and fails if it finds disallowed asyncio calls at
module scope.

Usage:
    python -m tools.check_asyncio_globals

To intentionally opt-out in a rare case, add this comment anywhere in the file:
    # allow-asyncio-globals
"""

from __future__ import annotations

from core.logging import get_biz_logger
from core.exceptions import safe_call

biz = get_biz_logger(__name__)


import argparse
import ast
import os
import sys
from dataclasses import dataclass
from pathlib import Path


DISALLOWED_ASYNCIO_ATTRS: set[str] = {
    # Primitives
    "Lock",
    "Event",
    "Queue",
    "LifoQueue",
    "PriorityQueue",
    "Semaphore",
    "BoundedSemaphore",
    "Condition",
    "Barrier",
    # Futures/Tasks
    "Future",
    "create_task",
    "ensure_future",
}


@dataclass(frozen=True)
class Finding:
    path: Path
    lineno: int
    col: int
    message: str


def _is_disallowed_call(node: ast.AST) -> bool:
    """True if node is a call to asyncio.<disallowed>."""

    if not isinstance(node, ast.Call):
        return False
    fn = node.func
    if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
        if fn.value.id == "asyncio" and fn.attr in DISALLOWED_ASYNCIO_ATTRS:
            return True
    return False


def _top_level_calls(module: ast.Module) -> list[ast.Call]:
    """Collect direct module-scope calls.

    We intentionally only look at the top-level statements (module.body).
    Calls inside functions/classes are allowed.
    """

    calls: list[ast.Call] = []
    for stmt in module.body:
        # x = asyncio.Lock()
        if isinstance(stmt, ast.Assign):
            if _is_disallowed_call(stmt.value):
                calls.append(stmt.value)
        # x: asyncio.Lock = asyncio.Lock()
        elif isinstance(stmt, ast.AnnAssign):
            if stmt.value is not None and _is_disallowed_call(stmt.value):
                calls.append(stmt.value)
        # asyncio.create_task(...)
        elif isinstance(stmt, ast.Expr):
            if _is_disallowed_call(stmt.value):
                calls.append(stmt.value)
        # with/for/try/if blocks at module scope can still run at import time.
        # We conservatively scan their direct bodies too.
        elif isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith)):
            calls.extend(_scan_block_stmt(stmt))
    return calls


def _scan_block_stmt(stmt: ast.AST) -> list[ast.Call]:
    """Scan import-time blocks (if/for/try/with) for disallowed calls."""

    calls: list[ast.Call] = []

    def scan_stmts(stmts: list[ast.stmt]) -> None:
        for s in stmts:
            if isinstance(s, ast.Assign) and _is_disallowed_call(s.value):
                calls.append(s.value)
            elif isinstance(s, ast.AnnAssign) and s.value is not None and _is_disallowed_call(s.value):
                calls.append(s.value)
            elif isinstance(s, ast.Expr) and _is_disallowed_call(s.value):
                calls.append(s.value)
            elif isinstance(s, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith)):
                calls.extend(_scan_block_stmt(s))

    if isinstance(stmt, ast.If):
        scan_stmts(stmt.body)
        scan_stmts(stmt.orelse)
    elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
        scan_stmts(stmt.body)
        scan_stmts(stmt.orelse)
    elif isinstance(stmt, ast.Try):
        scan_stmts(stmt.body)
        scan_stmts(stmt.orelse)
        scan_stmts(stmt.finalbody)
        for h in stmt.handlers:
            scan_stmts(h.body)
    elif isinstance(stmt, (ast.With, ast.AsyncWith)):
        scan_stmts(stmt.body)

    return calls


def scan_file(path: Path) -> list[Finding]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if "allow-asyncio-globals" in text:
        return []
    try:
        module = ast.parse(text, filename=str(path))
    except SyntaxError as e:
        # Keep the check strict; syntax errors should fail CI as well.
        return [Finding(path=path, lineno=e.lineno or 1, col=e.offset or 0, message=f"SyntaxError: {e.msg}")]

    findings: list[Finding] = []
    for call in _top_level_calls(module):
        # Best-effort: show asyncio.<attr>
        fn = call.func
        attr = "<call>"
        if isinstance(fn, ast.Attribute):
            attr = f"{getattr(fn.value, 'id', 'asyncio')}.{fn.attr}"

        findings.append(
            Finding(
                path=path,
                lineno=getattr(call, "lineno", 1),
                col=getattr(call, "col_offset", 0),
                message=(
                    f"Disallowed module-level asyncio call: {attr}(). "
                    "Create it lazily per event-loop (e.g., via core.loop_local.loop_local)."
                ),
            )
        )

    return findings


def iter_py_files(root: Path, *, exclude_dirs: set[str]) -> list[Path]:
    out: list[Path] = []
    for p in root.rglob("*.py"):
        # Skip hidden and excluded directories
        parts = set(p.parts)
        if any(part.startswith(".") for part in p.parts):
            continue
        if parts & exclude_dirs:
            continue
        out.append(p)
    return out


@safe_call(catch=(ValueError,), default=None, log_level="debug")
def _safe_relative_to(path: Path, cwd: Path) -> Path | None:
    """安全获取相对路径。"""
    return path.relative_to(cwd)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail if module-level asyncio primitives are created at import time")
    parser.add_argument(
        "--paths",
        nargs="*",
        default=None,
        help="Paths to scan (default: project source dirs)",
    )
    args = parser.parse_args(argv)

    project_root = Path(__file__).resolve().parents[1]
    default_paths = [
        project_root / "core",
        project_root / "api",
        project_root / "admin",
        project_root / "domain",
        project_root / "douban_hotlist",
        project_root / "forward_bridge",
        project_root / "integrations",
        project_root / "notifier",
        project_root / "ports",
        project_root / "tg_bot",
    ]

    scan_paths = [Path(p) for p in (args.paths or default_paths)]
    scan_paths = [p if p.is_absolute() else (project_root / p) for p in scan_paths]

    exclude_dirs = {"tests", "tools", "__pycache__"}
    findings: list[Finding] = []
    for sp in scan_paths:
        if not sp.exists():
            continue
        if sp.is_file() and sp.suffix == ".py":
            findings.extend(scan_file(sp))
        elif sp.is_dir():
            for f in iter_py_files(sp, exclude_dirs=exclude_dirs):
                findings.extend(scan_file(f))

    if not findings:
        return 0

    # Stable order
    findings = sorted(findings, key=lambda x: (str(x.path), x.lineno, x.col))
    cwd = Path(os.getcwd()).resolve()
    for f in findings:
        rel = f.path.resolve()
        rel_path = _safe_relative_to(rel, cwd)
        if rel_path is not None:
            rel = rel_path
        print(f"{rel}:{f.lineno}:{f.col}: {f.message}")

    print(f"\nFound {len(findings)} import-time asyncio global(s).")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
