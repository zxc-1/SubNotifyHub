from __future__ import annotations

from importlib import import_module
from typing import Any


def _rapid_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.RAPID)


def build_rapid_menu_text() -> str:
    return "⚡ 秒传任务\n\n请选择："


def build_rapid_menu_keyboard() -> dict[str, Any]:
    prefix = _rapid_cb_prefix()
    menu_prefix = str(import_module("tg_bot.callbacks.prefixes").CBPrefix.MENU)
    return {
        "inline_keyboard": [
            [{"text": "➕ 新建秒传", "callback_data": f"{prefix}new"}],
            [
                {"text": "📋 任务列表", "callback_data": f"{prefix}list:all"},
                {"text": "❌ 失败任务", "callback_data": f"{prefix}list:failed"},
            ],
            [{"text": "📂 目标目录", "callback_data": f"{prefix}dir"}],
            [
                {"text": "🔎 配置检查", "callback_data": f"{prefix}config"},
                {"text": "❓ 使用说明", "callback_data": f"{prefix}help"},
            ],
            [{"text": "⬅️ 返回", "callback_data": f"{menu_prefix}go:main"}],
        ]
    }
