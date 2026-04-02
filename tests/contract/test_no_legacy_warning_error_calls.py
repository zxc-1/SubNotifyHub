"""Contract: 禁止业务代码使用 legacy 的 `.warning/.error/.exception` 调用。

**Validates: Requirements 4, 5**

目标：把遗留的 stdlib logging 调用迁移到 BizLogger / BizLoggerAdapter 的
`warn()/fail()` 等方法，避免出现：
- logger.warning(...)
- logger.error(...)
- logger.exception(...)

允许范围：core/logging/ 内部实现文件（兼容层、格式化器等）。
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


_BANNED_ATTRS = {"warning", "error", "exception", "critical"}


def _is_allowed(path: Path) -> bool:
    rel = path.relative_to(REPO_ROOT)
    # 允许 core/logging 的实现细节（适配器/formatter/setup）。
    if rel.parts[:2] == ("core", "logging"):
        # 允许适配器/formatter 等实现细节，但 logging_setup 属于业务初始化逻辑，需遵循迁移要求。
        if rel.name != "logging_setup.py":
            return True
    # 测试文件本身不强制（但本 contract 只扫描业务代码）。
    if rel.parts and rel.parts[0] == "tests":
        return True
    # 规范文件/工具等无需扫描
    if rel.parts and rel.parts[0].startswith("."):
        return True
    return False


def _iter_py_files() -> list[Path]:
    out: list[Path] = []
    for p in REPO_ROOT.rglob("*.py"):
        rel = p.relative_to(REPO_ROOT)
        # Skip generated / non-runtime dirs
        if rel.parts and rel.parts[0] in {".kiro", ".github", ".codex", ".windsurf", ".shared"}:
            continue
        if rel.parts and rel.parts[0] in {"tools", "scripts"}:
            continue
        if rel.parts and rel.parts[0] == "tests":
            continue
        out.append(p)
    return out


def _is_logging_like(expr: ast.AST) -> bool:
    """Heuristic: is this expression a logger-like object?"""
    # logger.warning(...)
    if isinstance(expr, ast.Name) and expr.id in {"logger", "log", "root", "logging", "uvi_logger"}:
        return True
    # self.logger.warning(...)
    if isinstance(expr, ast.Attribute) and expr.attr in {"logger", "log", "root"}:
        return True
    # logging.getLogger(...).warning(...)
    if isinstance(expr, ast.Call):
        fn = expr.func
        if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
            if fn.value.id == "logging" and fn.attr == "getLogger":
                return True
    return False


def _find_banned_calls(src: str) -> list[tuple[int, str]]:
    hits: list[tuple[int, str]] = []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        # If code can't parse, let compileall/tests catch it.
        return hits

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        if func.attr not in _BANNED_ATTRS:
            continue
        if _is_logging_like(func.value):
            hits.append((getattr(node, "lineno", 0) or 0, func.attr))
    return hits


def test_no_legacy_warning_error_calls_in_business_code() -> None:
    offenders: list[str] = []
    for path in _iter_py_files():
        if _is_allowed(path):
            continue
        try:
            src = path.read_text("utf-8")
        except Exception:
            continue
        hits = _find_banned_calls(src)
        if hits:
            rel = path.relative_to(REPO_ROOT)
            # include only first few hits per file to keep failure readable
            preview = ", ".join([f"L{ln}:{attr}" for ln, attr in hits[:5]])
            offenders.append(f"{rel} ({preview})")

    assert not offenders, "发现遗留的 .warning/.error/.exception/.critical 调用，请迁移到 BizLogger 的 warn()/fail() 等方法：\n" + "\n".join(offenders[:50])
