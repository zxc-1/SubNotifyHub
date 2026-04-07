"""Contract: warn/fail 的“源代码消息”必须符合人话版业务日志模板。

目的：防止靠运行时兜底“补建议/补冒号”来糊弄；要求在**调用点**就写清楚：
[emoji] [操作描述]：[详细说明]。[建议/后续步骤]

校验范围：仅检查首参为**单行字符串字面量**的 warn/fail/warn_once 调用。
（复杂的动态拼接不在此 contract 内强制，但建议尽量写成字面量并用 KV 传参。）
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


# 明确的“后续动作”提示词。
_NEXT_STEP_TOKENS = (
    "建议",
    "请",
    "无需操作",
    "将自动",
    "将继续",
    "不影响",
    "可忽略",
    "如需",
    "可以",
    "将在",
    "将执行",
    "将跳过",
    "稍后重试",
    "联系管理员",
)

# 明确的“系统已做出处置/降级”结果词；业务入口日志写到这一步也算合格。
_OUTCOME_TOKENS = (
    "已自动",
    "已忽略",
    "已降级",
    "已写入",
    "已记录",
    "已回退",
    "自动重试",
    "已切换",
    "已复用",
    "已合并",
    "已停止",
    "已放弃",
    "已拒绝",
    "已进入",
    "已打开",
    "已关闭",
    "已跳过",
    "后重试",
    "详情见字段",
    "重启后",
    "将回退",
    "将拒绝",
    "无法继续",
    "主流程继续",
    "后续统计",
    "可能为空",
    "旧值保持不变",
    "需要重新尝试",
    "不会触发",
    "不会影响",
    "继续使用",
    "保留底层回执",
    "不再追加成功提示",
)

# 该 contract 聚焦“业务入口层/用户可感知链路”的源代码文案，
# 不强制底层 infra / adapter / provider 层写成客服话术。
_SKIP_PREFIXES = (
    ("core",),
    ("integrations",),
    ("notifier",),
    ("application",),
    ("tg_bot", "storage"),
)


def _iter_runtime_py_files() -> list[Path]:
    out: list[Path] = []
    for p in REPO_ROOT.rglob("*.py"):
        rel = p.relative_to(REPO_ROOT)
        if rel.parts and rel.parts[0] in {"tests", "tools", "scripts"}:
            continue
        if rel.parts and rel.parts[0].startswith("."):
            continue
        if rel.parts[:2] == ("core", "logging"):
            # 日志框架实现不在此 contract 范围内
            continue
        if any(rel.parts[: len(prefix)] == prefix for prefix in _SKIP_PREFIXES):
            continue
        out.append(p)
    return out


def _is_bizlog_call(func: ast.AST) -> bool:
    if not isinstance(func, ast.Attribute):
        return False
    if func.attr not in {"warn", "fail", "warn_once"}:
        return False
    # 排除 warnings.warn(...) 这类标准库告警，它不属于业务日志 DSL。
    if isinstance(func.value, ast.Name) and func.value.id == "warnings":
        return False
    return True


def _first_arg_static_text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                parts.append("{expr}")
        return "".join(parts)
    return None


def test_warn_fail_literal_messages_have_colon_and_next_steps() -> None:
    offenders: list[str] = []
    for path in _iter_runtime_py_files():
        try:
            src = path.read_text("utf-8")
        except Exception:
            continue

        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not _is_bizlog_call(node.func):
                continue
            if not node.args:
                continue
            msg = _first_arg_static_text(node.args[0])
            if not msg or "\n" in msg:
                continue
            has_colon = ("：" in msg) or (":" in msg)
            has_next = any(tok in msg for tok in _NEXT_STEP_TOKENS) or any(tok in msg for tok in _OUTCOME_TOKENS)
            if not has_colon or not has_next:
                rel = path.relative_to(REPO_ROOT)
                preview = msg.replace("\t", " ").strip()
                preview = (preview[:120] + "…") if len(preview) > 120 else preview
                offenders.append(f"{rel}: '{preview}'")

    assert not offenders, "发现不符合人话版业务日志模板的 warn/fail 字面量消息（缺少冒号或后续步骤）。请在调用点补齐：\n" + "\n".join(offenders[:80])
