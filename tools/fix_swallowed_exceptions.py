"""自动修复 Swallowed Exception 的工具

这个工具会扫描项目中的所有 "Swallowed exception" 标记，并将它们改为更合适的日志记录方式。

改进策略：
1. UI 操作失败（清除键盘、编辑消息等）：降级为 debug，因为这些是次要操作
2. 数据解析失败（类型转换、JSON 解析等）：使用 warn + 具体异常类型
3. 业务逻辑失败：使用 biz.warn 记录业务日志

Usage:
    python -m tools.fix_swallowed_exceptions  # 预览更改
    python -m tools.fix_swallowed_exceptions --apply --paths tg_bot  # 执行指定路径更改
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import List, Tuple


def classify_exception_context(file_path: str, line_num: int, context: str) -> str:
    """根据上下文分类异常类型，返回建议的日志级别和消息"""

    # UI 操作相关
    ui_keywords = [
        "tg_clear_keyboard",
        "tg_edit_message",
        "tg_send_message",
        "tg_answer_callback",
        "edit_message_kb",
        "clear_keyboard",
    ]

    # 数据解析相关
    parse_keywords = ["int(", "float(", "json.loads", "json.dumps", ".split(", "parse_", "extract_"]

    # 业务逻辑相关
    business_keywords = ["subscribe", "create_", "update_", "delete_", "resolve_", "fetch_", "process_"]

    context_lower = context.lower()

    # 检查是否是 UI 操作
    if any(kw in context for kw in ui_keywords):
        return "ui_operation"

    # 检查是否是数据解析
    if any(kw in context for kw in parse_keywords):
        return "data_parsing"

    # 检查是否是业务逻辑
    if any(kw in context_lower for kw in business_keywords):
        return "business_logic"

    return "unknown"


def generate_replacement(exception_type: str, context: str, file_path: str) -> str:
    """生成替换的日志代码"""

    if exception_type == "ui_operation":
        # UI 操作失败不重要，降级为 debug
        return 'logger.debug("UI 操作失败（已忽略）", exc_info=True)'

    elif exception_type == "data_parsing":
        # 数据解析失败，使用 warn
        return 'logger.warning("数据解析失败", exc_info=True)'

    elif exception_type == "business_logic":
        # 业务逻辑失败，使用 biz.warn
        return 'biz.warning("操作失败", exc_info=True)'

    else:
        # 未知类型，保守处理
        return 'logger.debug("操作失败", exc_info=True)'


def fix_file(file_path: Path, dry_run: bool = False) -> Tuple[int, List[str]]:
    """修复单个文件中的 Swallowed exception"""

    try:
        content = file_path.read_text(encoding="utf-8")
    except Exception as e:
        return 0, [f"读取文件失败: {e}"]

    # 查找所有 Swallowed exception
    pattern = r'logger\.exception\("Swallowed exception in [^"]+"\)'
    matches = list(re.finditer(pattern, content))

    if not matches:
        return 0, []

    changes = []
    new_content = content

    # 从后往前替换，避免位置偏移
    for match in reversed(matches):
        start, end = match.span()

        # 获取上下文（前后各100个字符）
        context_start = max(0, start - 100)
        context_end = min(len(content), end + 100)
        context = content[context_start:context_end]

        # 分类异常
        exception_type = classify_exception_context(str(file_path), 0, context)

        # 生成替换代码
        replacement = generate_replacement(exception_type, context, str(file_path))

        # 记录更改
        line_num = content[:start].count("\n") + 1
        changes.append(f"  行 {line_num}: {exception_type} -> {replacement}")

        # 执行替换
        new_content = new_content[:start] + replacement + new_content[end:]

    if not dry_run:
        file_path.write_text(new_content, encoding="utf-8")

    return len(matches), changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="修复项目中的 Swallowed Exception")
    parser.add_argument("--apply", action="store_true", help="实际修改文件；默认只预览")
    parser.add_argument("--dry-run", action="store_true", help="预览更改而不实际修改文件（默认行为，保留兼容）")
    parser.add_argument("--paths", nargs="+", help="指定要处理的目录或文件")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[1]
    dry_run = not bool(args.apply)
    if args.apply and not args.paths:
        print("拒绝执行：--apply 必须同时指定 --paths，避免全仓 codemod 误写。")
        return 2

    # 确定要扫描的路径
    if args.paths:
        scan_paths = [repo_root / p for p in args.paths]
    else:
        scan_paths = [repo_root]

    # 收集所有 Python 文件
    py_files = []
    for scan_path in scan_paths:
        if scan_path.is_file():
            py_files.append(scan_path)
        else:
            py_files.extend(scan_path.rglob("*.py"))

    # 排除某些目录
    exclude_dirs = {".venv", "venv", "__pycache__", ".git", "node_modules"}
    py_files = [f for f in py_files if not any(ex in f.parts for ex in exclude_dirs)]

    print(f"{'[预览模式]' if dry_run else '[执行模式]'} 扫描 {len(py_files)} 个 Python 文件...")
    print()

    total_fixes = 0
    fixed_files = []

    for py_file in sorted(py_files):
        count, changes = fix_file(py_file, dry_run=dry_run)
        if count > 0:
            total_fixes += count
            fixed_files.append((py_file, count, changes))
            try:
                rel_path = py_file.relative_to(repo_root)
            except ValueError:
                rel_path = py_file
            print(f"✓ {rel_path}: {count} 处修复")
            for change in changes:
                print(change)
            print()

    print("=" * 60)
    print(f"总计: {total_fixes} 处 Swallowed Exception")
    print(f"涉及文件: {len(fixed_files)} 个")

    if dry_run:
        print("\n这是预览模式。要实际执行修改，请运行:")
        print("  python -m tools.fix_swallowed_exceptions --apply --paths <path>")
    else:
        print("\n✅ 修复完成！")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
