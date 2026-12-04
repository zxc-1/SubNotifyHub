"""静默异常扫描工具：识别代码库中的宽泛异常捕获模式。

扫描以下模式：
1. `except Exception: pass` - 完全静默的异常捕获
2. `except Exception: logger.exception(...)` - 仅记录但未正确处理的异常
3. `except Exception as e: pass` - 带别名的静默捕获
4. `except: pass` - 裸 except 静默捕获

输出：
- 文件路径、行号、代码片段
- 按优先级排序（core > integrations > tg_bot > notifier > tools）

Usage:
    python -m tools.scan_swallowed_exceptions
    python -m tools.scan_swallowed_exceptions --paths core integrations
    python -m tools.scan_swallowed_exceptions --json  # JSON 格式输出
    python -m tools.scan_swallowed_exceptions --summary  # 仅显示统计摘要

Requirements: 4.1, 4.2, 4.4
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Iterable


class Priority(IntEnum):
    """模块优先级，数值越小优先级越高"""

    CORE = 1
    INTEGRATIONS = 2
    TG_BOT = 3
    NOTIFIER = 4
    FORWARD_BRIDGE = 5
    ADMIN = 6
    API = 7
    DOMAIN = 8
    DOUBAN_HOTLIST = 9
    PORTS = 10
    TOOLS = 11
    OTHER = 99


# 模块路径前缀到优先级的映射
PRIORITY_MAP: dict[str, Priority] = {
    "core/": Priority.CORE,
    "integrations/": Priority.INTEGRATIONS,
    "tg_bot/": Priority.TG_BOT,
    "notifier/": Priority.NOTIFIER,
    "forward_bridge/": Priority.FORWARD_BRIDGE,
    "admin/": Priority.ADMIN,
    "api/": Priority.API,
    "domain/": Priority.DOMAIN,
    "douban_hotlist/": Priority.DOUBAN_HOTLIST,
    "ports/": Priority.PORTS,
    "tools/": Priority.TOOLS,
}

REPO_ROOT = Path(__file__).resolve().parents[1]
BLOCKING_PATTERN_TYPES = {"exception_pass", "bare_except_pass"}
LOG_ONLY_PATTERN_TYPES = {"exception_logger_only", "bare_except_logger"}


@dataclass
class Finding:
    """扫描发现的问题"""

    path: Path
    lineno: int
    col: int
    pattern_type: str  # "pass", "logger_only", "bare_except"
    code_snippet: str
    priority: Priority = field(default=Priority.OTHER)

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "lineno": self.lineno,
            "col": self.col,
            "pattern_type": self.pattern_type,
            "code_snippet": self.code_snippet,
            "priority": self.priority.name,
        }


def get_priority(path: Path, root: Path) -> Priority:
    """根据文件路径获取优先级"""
    try:
        rel = str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return Priority.OTHER

    for prefix, priority in PRIORITY_MAP.items():
        if rel.startswith(prefix):
            return priority
    return Priority.OTHER


def get_code_snippet(source_lines: list[str], lineno: int, context: int = 2) -> str:
    """获取代码片段，包含上下文行"""
    start = max(0, lineno - 1 - context)
    end = min(len(source_lines), lineno + context)

    lines = []
    for i in range(start, end):
        marker = ">>> " if i == lineno - 1 else "    "
        lines.append(f"{marker}{i + 1:4d}: {source_lines[i].rstrip()}")

    return "\n".join(lines)


def _run(cmd: list[str], *, cwd: Path = REPO_ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd), text=True, capture_output=True)


def _git_available(root: Path) -> bool:
    return (root / ".git").exists()


def _normalize_python_paths(root: Path, lines: Iterable[str]) -> list[Path]:
    paths: list[Path] = []
    seen: set[Path] = set()
    for line in lines:
        raw = str(line or "").strip()
        if not raw:
            continue
        path = (root / raw).resolve()
        if path.suffix != ".py" or not path.exists() or root not in path.parents:
            continue
        if any(part in {".venv", "venv", "build", "dist"} for part in path.parts):
            continue
        if path in seen:
            continue
        seen.add(path)
        paths.append(path)
    return paths


def _worktree_python_files(root: Path) -> list[Path]:
    candidates: list[Path] = []
    for cmd in (
        ["git", "diff", "--name-only", "--diff-filter=AMCR"],
        ["git", "diff", "--name-only", "--cached", "--diff-filter=AMCR"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    ):
        proc = _run(cmd, cwd=root)
        if proc.returncode == 0:
            candidates.extend(_normalize_python_paths(root, proc.stdout.splitlines()))

    uniq: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        uniq.append(path)
    return uniq


def _changed_python_files(root: Path) -> list[Path]:
    if not _git_available(root):
        return []

    base: str | None = None
    base_ref = str(os.getenv("GITHUB_BASE_REF") or "").strip()
    if base_ref:
        remote_ref = f"origin/{base_ref}"
        _run(["git", "fetch", "--all", "--prune", "--tags"], cwd=root)
        merge_base = _run(["git", "merge-base", "HEAD", remote_ref], cwd=root)
        if merge_base.returncode == 0:
            base = merge_base.stdout.strip() or None
    else:
        prev = _run(["git", "rev-parse", "HEAD~1"], cwd=root)
        if prev.returncode == 0:
            base = prev.stdout.strip() or None

    if not base:
        return _worktree_python_files(root)

    diff = _run(
        [
            "git",
            "diff",
            "--name-only",
            "--diff-filter=AMCR",
            f"{base}...HEAD",
        ],
        cwd=root,
    )
    if diff.returncode != 0:
        return _worktree_python_files(root)

    paths = _normalize_python_paths(root, diff.stdout.splitlines())
    if paths:
        return paths
    return _worktree_python_files(root)


def is_pass_only(body: list[ast.stmt]) -> bool:
    """检查 except 块是否只包含 pass"""
    if len(body) == 1 and isinstance(body[0], ast.Pass):
        return True
    return False


def is_logger_exception_only(body: list[ast.stmt]) -> bool:
    """检查 except 块是否只包含 logger.exception 调用"""
    if len(body) != 1:
        return False

    stmt = body[0]
    if not isinstance(stmt, ast.Expr):
        return False

    call = stmt.value
    if not isinstance(call, ast.Call):
        return False

    func = call.func
    if isinstance(func, ast.Attribute):
        # logger.exception(...) 或 log.exception(...)
        if func.attr == "exception":
            if isinstance(func.value, ast.Name):
                return func.value.id in ("logger", "log", "logging", "_logger", "_log")

    return False


def is_broad_exception_handler(handler: ast.ExceptHandler) -> bool:
    """检查是否是宽泛的异常处理器"""
    # 裸 except:
    if handler.type is None:
        return True

    # except Exception:
    if isinstance(handler.type, ast.Name) and handler.type.id == "Exception":
        return True

    # except BaseException:
    if isinstance(handler.type, ast.Name) and handler.type.id == "BaseException":
        return True

    return False


class SwallowedExceptionVisitor(ast.NodeVisitor):
    """AST 访问器，查找静默异常模式"""

    def __init__(self, source_lines: list[str]):
        self.source_lines = source_lines
        self.findings: list[tuple[int, int, str]] = []  # (lineno, col, pattern_type)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if not is_broad_exception_handler(node):
            self.generic_visit(node)
            return

        # 检查是否是 pass only
        if is_pass_only(node.body):
            pattern_type = "bare_except_pass" if node.type is None else "exception_pass"
            self.findings.append((node.lineno, node.col_offset, pattern_type))
        # 检查是否只有 logger.exception
        elif is_logger_exception_only(node.body):
            pattern_type = "bare_except_logger" if node.type is None else "exception_logger_only"
            self.findings.append((node.lineno, node.col_offset, pattern_type))

        self.generic_visit(node)


def scan_file(path: Path, source_lines: list[str] | None = None) -> list[tuple[int, int, str]]:
    """扫描单个文件，返回发现的问题列表"""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []

    # 跳过包含 opt-out 注释的文件
    if "# allow-swallowed-exceptions" in text:
        return []

    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError:
        return []

    lines = text.splitlines() if source_lines is None else source_lines
    visitor = SwallowedExceptionVisitor(lines)
    visitor.visit(tree)

    return visitor.findings


def iter_py_files(root: Path, paths: list[Path], exclude_dirs: set[str]) -> Iterable[Path]:
    """迭代 Python 文件"""
    for p in paths:
        if not p.exists():
            continue

        if p.is_file() and p.suffix == ".py":
            yield p
        elif p.is_dir():
            for f in p.rglob("*.py"):
                # 跳过隐藏目录和排除目录。只看扫描目录下面的路径段：仓库放在 .worktrees/ 下时，上层目录不能让全部文件都被跳过
                rel_parts = f.relative_to(p).parts
                if any(part.startswith(".") for part in rel_parts):
                    continue
                if set(rel_parts) & exclude_dirs:
                    continue
                yield f


def scan_codebase(
    root: Path,
    paths: list[Path] | None = None,
    exclude_dirs: set[str] | None = None,
) -> list[Finding]:
    """扫描代码库，返回所有发现的问题"""
    if exclude_dirs is None:
        exclude_dirs = {"__pycache__", ".git", ".venv", "venv", "node_modules"}

    if paths is None:
        # 默认扫描目录
        paths = [
            root / "core",
            root / "integrations",
            root / "tg_bot",
            root / "notifier",
            root / "forward_bridge",
            root / "admin",
            root / "api",
            root / "domain",
            root / "douban_hotlist",
            root / "ports",
            root / "tools",
        ]

    findings: list[Finding] = []

    for file_path in iter_py_files(root, paths, exclude_dirs):
        try:
            text = file_path.read_text(encoding="utf-8", errors="replace")
            source_lines = text.splitlines()
        except Exception:
            continue

        file_findings = scan_file(file_path, source_lines)
        priority = get_priority(file_path, root)

        for lineno, col, pattern_type in file_findings:
            snippet = get_code_snippet(source_lines, lineno)
            findings.append(
                Finding(
                    path=file_path,
                    lineno=lineno,
                    col=col,
                    pattern_type=pattern_type,
                    code_snippet=snippet,
                    priority=priority,
                )
            )

    # 按优先级和文件路径排序
    findings.sort(key=lambda f: (f.priority, str(f.path), f.lineno))

    return findings


def _split_findings(findings: list[Finding]) -> tuple[list[Finding], list[Finding]]:
    blocking = [finding for finding in findings if finding.pattern_type in BLOCKING_PATTERN_TYPES]
    logged = [finding for finding in findings if finding.pattern_type not in BLOCKING_PATTERN_TYPES]
    return blocking, logged


def format_finding(finding: Finding, root: Path, verbose: bool = True) -> str:
    """格式化单个发现"""
    try:
        rel_path = finding.path.relative_to(root)
    except ValueError:
        rel_path = finding.path

    pattern_desc = {
        "exception_pass": "except Exception: pass",
        "exception_logger_only": "except Exception: logger.exception(...) only",
        "bare_except_pass": "except: pass (bare except)",
        "bare_except_logger": "except: logger.exception(...) only (bare except)",
    }.get(finding.pattern_type, finding.pattern_type)

    header = f"[{finding.priority.name}] {rel_path}:{finding.lineno}:{finding.col}"

    if verbose:
        return f"{header}\n  Pattern: {pattern_desc}\n{finding.code_snippet}\n"
    else:
        return f"{header} - {pattern_desc}"


def print_summary(findings: list[Finding], *, scope_label: str = "codebase") -> None:
    """打印统计摘要"""
    by_priority: dict[Priority, int] = {}
    by_pattern: dict[str, int] = {}
    blocking, logged = _split_findings(findings)

    for f in findings:
        by_priority[f.priority] = by_priority.get(f.priority, 0) + 1
        by_pattern[f.pattern_type] = by_pattern.get(f.pattern_type, 0) + 1

    print("\n=== 统计摘要 ===")
    print(f"扫描范围: {scope_label}")
    print(f"总计发现: {len(findings)} 处静默异常")
    print(f"阻塞问题: {len(blocking)}")
    print(f"仅记录问题: {len(logged)}")

    print("\n按优先级分布:")
    for priority in sorted(by_priority.keys()):
        print(f"  {priority.name}: {by_priority[priority]}")

    print("\n按模式分布:")
    pattern_desc = {
        "exception_pass": "except Exception: pass",
        "exception_logger_only": "except Exception: logger.exception only",
        "bare_except_pass": "except: pass",
        "bare_except_logger": "except: logger.exception only",
    }
    for pattern, count in sorted(by_pattern.items(), key=lambda x: -x[1]):
        desc = pattern_desc.get(pattern, pattern)
        print(f"  {desc}: {count}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="扫描代码库中的静默异常捕获模式")
    parser.add_argument(
        "--paths",
        nargs="*",
        default=None,
        help="要扫描的路径（默认：项目源代码目录）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="仅显示统计摘要",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        default=True,
        help="显示详细代码片段（默认开启）",
    )
    parser.add_argument(
        "--brief",
        action="store_true",
        help="简洁输出，不显示代码片段",
    )
    parser.add_argument(
        "--changed-only",
        action="store_true",
        help="仅扫描当前 Git diff 中新增/修改的 Python 文件；退出码只阻塞 silent pass 模式",
    )

    args = parser.parse_args(argv)

    project_root = REPO_ROOT

    # 处理路径参数
    scan_paths: list[Path] | None = None
    if args.paths:
        scan_paths = []
        for p in args.paths:
            path = Path(p)
            if not path.is_absolute():
                path = project_root / path
            scan_paths.append(path)
    elif args.changed_only:
        scan_paths = _changed_python_files(project_root)

    # 扫描代码库
    findings = scan_codebase(project_root, scan_paths)
    blocking, logged = _split_findings(findings)
    if args.changed_only:
        scope_label = "changed files"
    elif args.paths:
        scope_label = "explicit paths"
    else:
        scope_label = "codebase"

    # 输出结果
    if args.json:
        output = {
            "total": len(findings),
            "blocking_total": len(blocking),
            "logged_only_total": len(logged),
            "scope": scope_label,
            "findings": [f.to_dict() for f in findings],
        }
        print(json.dumps(output, indent=2, ensure_ascii=False))
    elif args.summary:
        print_summary(findings, scope_label=scope_label)
    else:
        verbose = not args.brief
        for finding in findings:
            print(format_finding(finding, project_root, verbose=verbose))

        print_summary(findings, scope_label=scope_label)

    if args.changed_only:
        return min(len(blocking), 255)

    # 返回发现数量作为退出码（0 表示无问题，非 0 表示有问题）
    return min(len(findings), 255)


if __name__ == "__main__":
    raise SystemExit(main())
