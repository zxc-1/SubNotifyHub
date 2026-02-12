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
import sys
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
                # 跳过隐藏目录和排除目录
                parts = set(f.parts)
                if any(part.startswith(".") for part in f.parts):
                    continue
                if parts & exclude_dirs:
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
            findings.append(Finding(
                path=file_path,
                lineno=lineno,
                col=col,
                pattern_type=pattern_type,
                code_snippet=snippet,
                priority=priority,
            ))
    
    # 按优先级和文件路径排序
    findings.sort(key=lambda f: (f.priority, str(f.path), f.lineno))
    
    return findings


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


def print_summary(findings: list[Finding]) -> None:
    """打印统计摘要"""
    by_priority: dict[Priority, int] = {}
    by_pattern: dict[str, int] = {}
    
    for f in findings:
        by_priority[f.priority] = by_priority.get(f.priority, 0) + 1
        by_pattern[f.pattern_type] = by_pattern.get(f.pattern_type, 0) + 1
    
    print("\n=== 统计摘要 ===")
    print(f"总计发现: {len(findings)} 处静默异常")
    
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
    parser = argparse.ArgumentParser(
        description="扫描代码库中的静默异常捕获模式"
    )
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
    
    args = parser.parse_args(argv)
    
    project_root = Path(__file__).resolve().parents[1]
    
    # 处理路径参数
    scan_paths: list[Path] | None = None
    if args.paths:
        scan_paths = []
        for p in args.paths:
            path = Path(p)
            if not path.is_absolute():
                path = project_root / path
            scan_paths.append(path)
    
    # 扫描代码库
    findings = scan_codebase(project_root, scan_paths)
    
    # 输出结果
    if args.json:
        output = {
            "total": len(findings),
            "findings": [f.to_dict() for f in findings],
        }
        print(json.dumps(output, indent=2, ensure_ascii=False))
    elif args.summary:
        print_summary(findings)
    else:
        verbose = not args.brief
        for finding in findings:
            print(format_finding(finding, project_root, verbose=verbose))
        
        print_summary(findings)
    
    # 返回发现数量作为退出码（0 表示无问题，非 0 表示有问题）
    return min(len(findings), 255)


if __name__ == "__main__":
    raise SystemExit(main())
