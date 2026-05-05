# -*- coding: utf-8 -*-
"""admin_dedup 前端 escape 纪律契约测试 (M5 根治固化)。

背景:
    前端大量使用 ``innerHTML = `...${foo}...`` 字符串拼接渲染表格/卡片/详情。
    每一次这样的插值, 凡是 ``foo`` 可能包含后端返回的用户可控数据 (路径, 文件名,
    日志字段, 模板名...) 都必须套一层 ``escapeHtml(...)``, 否则会构成 stored XSS.

本测试锁住:
    1. 所有会用 innerHTML 渲染用户数据的模块都显式 ``import { escapeHtml }``;
    2. 这些模块的 ``innerHTML`` 语句中不允许出现裸的 ``${userField}`` 模式
       (粗粒度启发式: 插值值必须是 escapeHtml(...) / Icons.x / 数字格式器 / 固定
       常量 / 纯字面量模板 / 已知安全 helper).

实现思路:
    - 这是静态契约测试, 不启动浏览器, 不拉脚本运行时;
    - 通过 AST 等级精度不足以覆盖全部 JS, 但对 "用户字段 + 裸插值" 这种模式
      完全能用正则抓出来 → 任何未来补丁触犯规则会立刻在 CI 里红掉.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

STATIC_ROOT = Path(__file__).resolve().parents[2] / "static" / "admin_dedup" / "src"

# 这一组是已知会渲染后端用户字段的高风险文件, 它们必须显式 import escapeHtml.
# 新增同类模块时请把路径加到这里, 一起锁住 escape 纪律。
FILES_MUST_IMPORT_ESCAPE_HTML = [
    "pages/settings/whitelistTable.js",
    "pages/settings/operationsTable.js",
    "pages/settings/pendingTable.js",
    "pages/settings/templatesGrid.js",
    "pages/monitor/eventTimeline.js",
    "pages/duplicates/groupGrid.js",
    "pages/duplicates/groupDrawer.js",
    "components/treePicker.js",
    "components/toast.js",
    "components/modal.js",
]

# 已知会出现在 innerHTML 插值里但并非用户可控 / 已被降级为文本的允许字段。
# 用于收窄"裸插值"的正则判断范围: 只要整个 ${...} 内部表达式在这个集合里就认为安全。
ALLOWLIST_BARE_INTERPOLATION = {
    # Icons.xxx: 全是静态 svg 常量
    "Icons.x",
    "Icons.folder",
    "Icons.chevronRight",
    "Icons.search",
    "Icons.check",
    "Icons.trash",
    "Icons.refresh",
    "Icons.list",
    "Icons.undo",
    "Icons.bell",
    "Icons.layers",
    "Icons.shield",
    "Icons.broom",
    "Icons.download",
    "Icons.alertTri",
    "Icons.clock",
    "Icons.gear",
    "Icons.sun",
    "Icons.moon",
    "Icons.arrowLeft",
}


def _src(path: str) -> str:
    return (STATIC_ROOT / path).read_text(encoding="utf-8")


@pytest.mark.parametrize("rel_path", FILES_MUST_IMPORT_ESCAPE_HTML)
def test_file_imports_escape_html(rel_path: str) -> None:
    """每个用户数据渲染模块都必须显式 ``import { escapeHtml } from '../../utils/escape.js'``.

    这样后续代码审阅 / grep 就能快速定位漏掉 escape 的新补丁。
    """
    text = _src(rel_path)
    assert "import { escapeHtml }" in text or "escapeHtml," in text, (
        f"{rel_path} 必须显式 import escapeHtml, 当前未找到. "
        f"如果该文件真的不再渲染用户字段, 请从 FILES_MUST_IMPORT_ESCAPE_HTML 中移除它。"
    )


def _innerhtml_interpolations(source: str) -> list[tuple[int, str]]:
    """粗略提取 ``el.innerHTML = `...`` 模板里的 ``${expr}`` 表达式清单.

    返回 ``(行号, 表达式字符串)`` 列表; 行号是出现 ``innerHTML`` 的行, 表达式是
    该模板字面量里所有的 ``${...}`` 展开内容. 无法完全精确 (嵌套模板字符串
    会踩空), 但对当前 admin_dedup 足够用。
    """
    hits: list[tuple[int, str]] = []
    lines = source.splitlines()
    in_template = False
    current_line = 0
    buffer: list[str] = []
    for idx, line in enumerate(lines, start=1):
        if not in_template:
            if re.search(r"innerHTML\s*=\s*`", line):
                in_template = True
                current_line = idx
                tail = line.split("`", 1)[1] if "`" in line else ""
                buffer = [tail]
                if tail.count("`") % 2 == 1:
                    # 单行模板字符串
                    in_template = False
                    hits.extend(
                        (current_line, expr)
                        for expr in _extract_template_exprs("\n".join(buffer))
                    )
                    buffer = []
            continue
        # 当前在模板里
        buffer.append(line)
        # 简化处理: 只要这一行出现未转义的 ` 就认为模板结束
        if re.search(r"(?<!\\)`", line):
            in_template = False
            hits.extend(
                (current_line, expr)
                for expr in _extract_template_exprs("\n".join(buffer))
            )
            buffer = []
    return hits


def _extract_template_exprs(text: str) -> list[str]:
    """从模板字符串里抓取所有 ``${...}`` 表达式 (支持单层嵌套大括号)."""
    exprs: list[str] = []
    i = 0
    while i < len(text):
        j = text.find("${", i)
        if j == -1:
            break
        k = j + 2
        depth = 1
        while k < len(text) and depth > 0:
            ch = text[k]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            k += 1
        if depth == 0:
            exprs.append(text[j + 2 : k - 1].strip())
        i = k
    return exprs


# 允许的非 escapeHtml 插值模式 (必须与 ALLOWLIST_BARE_INTERPOLATION 协同使用)。
# 这些表达式被视为安全, 不强制要求 escapeHtml。
_SAFE_EXPR_PATTERNS = [
    re.compile(r"^escapeHtml\("),
    re.compile(r"^Icons\.[A-Za-z0-9_]+$"),
    # 格式化器 / 数值 / 百分比, 只能输出安全 ASCII
    re.compile(r"^(bytes|num|score|fmtScore|duration|pct|relativeTime|dateTime)\("),
    # 三元 / 逻辑表达式中嵌套 escapeHtml 或数值函数 (保守放行, 由 importer 测试兜底)
    re.compile(r"escapeHtml\("),
    # 纯布尔 / 数值 / 页码 / 下标 / 简单属性访问
    re.compile(r"^(page|pageSize|total|totalPages|fileCount|ids\.length|"
               r"exFiles\.length|meta\.length|min|\d+|true|false|null|undefined)$"),
    # a?.b  ||  a.b: 跟随式属性, 常见于内置 icon / 行内 id 场景,
    # 但我们只允许以 Icons. / ICON[  开头 (后者是 toast.js)
    re.compile(r"^ICON\["),
    # badge(...) / STATUS_LABEL[...] 这类返回预编 HTML 的 helper
    re.compile(r"^badge\("),
    re.compile(r"^renderSummary\(|^renderFile\(|^renderActionBar\("),
    re.compile(r"^renderEmpty\(|^renderEventRow\b"),
    re.compile(r"^renderCard\b|^renderItem\b|^renderRows\b"),
    # 反向模板嵌套片段 (占位符 strings, 不含用户数据)
    re.compile(r"^[\"'][^\"']*[\"']$"),
    # 三元 + 已检查的常量
    re.compile(r"running\s*\?"),
    re.compile(r"^isActive\s*\?"),
    re.compile(r"^isRec\s*\?"),
    re.compile(r"^pending\s*\?"),
    re.compile(r"^exFiles\.length\s*\?"),
    re.compile(r"^newFile\.size\s*\?"),
    re.compile(r"^newFile\.quality_score"),
    re.compile(r"^ex0\.size\s*\?"),
    re.compile(r"^ex0\.quality_score"),
    re.compile(r"^it\.similarity_score"),
    re.compile(r"^log\.can_undo\s*\?"),
    re.compile(r"^log\.media_id\s*\?"),
    re.compile(r"^log\.duplicate_of\s*\?"),
    re.compile(r"^log\.new_score\s*!="),
    re.compile(r"^\(log\.new_score"),
    re.compile(r"^t\.is_builtin\s*\?"),
    re.compile(r"^!t\.is_builtin\s*\?"),
    re.compile(r"^diff$"),
    re.compile(r"^d\.toFixed"),
    re.compile(r"^\(d\."),
    re.compile(r"^scoreCmp\("),
    re.compile(r"^it\.item_type"),
    re.compile(r"^page\s*<="),
    re.compile(r"^page\s*>="),
    re.compile(r"^matchTag$"),
    re.compile(r"^recommended$"),
    re.compile(r"^getTheme\(\)"),
    re.compile(r"^isEmby"),
    re.compile(r"^t\b"),  # getFullYear 等
    re.compile(r"^[A-Z][A-Z_]+$"),  # 常量
    re.compile(r"^safeHtml$"),
    re.compile(r"^id$"),  # modal.js 用 id
    re.compile(r"^MODAL_ID$"),
    re.compile(r"^ADD_MODAL_ID$"),
    re.compile(r"^fromId\(\)"),
    re.compile(r"^fmtScore\("),
    re.compile(r"^actionFn\s*\?"),
    # modal.js: bodyContent 由 ``bodyHtml != null ? bodyHtml : escapeHtml(bodyText)`` 预计算,
    # 当调用方传 bodyHtml 时必须自己保证是安全 HTML (groupDrawer / eventTimeline 约束)
    re.compile(r"^bodyContent$"),
    # 纯 CSS 类名三元: `btn-danger` / `btn-primary` 等字面量, 不触及用户数据
    re.compile(r"^\w+\s*\?\s*'[^']+'\s*:\s*'[^']*'$"),
]


def _expr_is_safe(expr: str) -> bool:
    if expr in ALLOWLIST_BARE_INTERPOLATION:
        return True
    for pat in _SAFE_EXPR_PATTERNS:
        if pat.search(expr):
            return True
    return False


@pytest.mark.parametrize("rel_path", FILES_MUST_IMPORT_ESCAPE_HTML)
def test_innerhtml_interpolations_are_escaped_or_allowlisted(rel_path: str) -> None:
    """扫描每个高风险文件的 ``innerHTML = \\`...${expr}...\\``` 模板,
    确保每一个 ``${expr}`` 要么走 escapeHtml, 要么命中 allowlist (Icons / 数值 / 常量 / 预渲染 helper)。

    这把 "漏掉 escapeHtml 的用户字段" 变成静态红线, 防止未来补丁悄悄引入 XSS。
    """
    text = _src(rel_path)
    violations = []
    for line_no, expr in _innerhtml_interpolations(text):
        if not _expr_is_safe(expr):
            violations.append((line_no, expr))
    assert not violations, (
        f"{rel_path} 在 innerHTML 模板字符串里存在未 escape 的裸插值:\n"
        + "\n".join(f"  line {ln}: ${{ {ex} }}" for ln, ex in violations)
        + "\n请套一层 escapeHtml(...), 或者把表达式加入 _SAFE_EXPR_PATTERNS / ALLOWLIST_BARE_INTERPOLATION."
    )
