"""Douban hotlist feature: inline keyboard builders.

Keep this module free of DB/network/Telegram I/O for easier testing.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional


def _hotlist_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.HOTLIST)


def _build_keyboard(
    *,
    token: str,
    subscribed: bool,
    list_url: str,
    notify_new: bool,
    notify_auto: bool,
    auto_create_on: bool,
    preview_subject_ids: List[str],
    page_size: int = 20,
    back_token: Optional[str] = None,
    view: str = "main",
    sub_policy: str = "new_only",
    home_token: Optional[str] = None,
) -> list:
    """Build inline keyboard.

    目标：按钮少、每个按钮都有意义、切换立即刷新。

    - 仅提供“订阅”：默认只追订阅后新出的
    - 订阅默认追新；“包含当前”只在订阅当下按订阅规则额外处理一次当前榜单前 10 名
        - 不提供“忽略1/2/3/4”这种快捷按钮
    """

    rows: list[list[dict]] = []

    # Preview items are rendered as clickable titles in message text (HTML anchors),
    # so we deliberately do NOT add per-item URL buttons here.

    v = "more" if str(view or "").lower() in ("more", "advanced") else "main"
    varg = f":v={v}"
    prefix = _hotlist_cb_prefix()

    def _cb(a: str, extra: str = "") -> str:
        return f"{prefix}{a}:{token}{extra}{varg}"

    # Top navigation row
    nav: List[Dict[str, Any]] = []
    if back_token:
        nav.append({"text": "⬅️ 返回", "callback_data": f"{prefix}menu:{back_token}"})
    if home_token:
        nav.append({"text": "🏠 首页", "callback_data": f"{prefix}root:{home_token}"})
    if nav:
        rows.append(nav)

    # ---------------- Main view ----------------
    if v == "main":
        if subscribed:
            # 已移除：模式/新增推送/日报相关开关（仅保留自动建任务能力）
            rows.append(
                [
                    {"text": "🧹 规则", "callback_data": _cb("rules")},
                    {"text": "🧰 更多", "callback_data": f"{prefix}more:{token}:v=main"},
                ]
            )
            rows.append(
                [
                    {"text": "❌ 取消订阅", "callback_data": _cb("unsub")},
                    {"text": "🔄 刷新", "callback_data": _cb("refresh")},
                ]
            )
        else:
            rows.append(
                [
                    {"text": "➕ 订阅（追新）", "callback_data": _cb("sub_new")},
                    {"text": "➕ 订阅（包含当前）", "callback_data": _cb("sub_include")},
                ]
            )
            rows.append(
                [
                    {"text": "📖 说明", "callback_data": _cb("howto")},
                    {"text": "🔥 热门榜单", "callback_data": _cb("builtinsgoto")},
                ]
            )

        if not subscribed:
            rows.append([{"text": "🔄 刷新", "callback_data": _cb("refresh")}])

        if list_url:
            rows.append([{"text": "🌐 打开榜单", "url": str(list_url)}])

        return rows

    # ---------------- Advanced view ----------------
    rows.append(
        [
            {"text": "⬅️ 返回主面板", "callback_data": f"{prefix}main:{token}:v=more"},
            {"text": "🔄 刷新", "callback_data": _cb("refresh")},
        ]
    )

    # Advanced / low-frequency operations

    if subscribed:
        rows.append(
            [
                {"text": "🧹 清空规则", "callback_data": _cb("ruleclear")},
                {"text": "🗑 清空忽略", "callback_data": _cb("igclear")},
            ]
        )

    if list_url:
        rows.append([{"text": "🌐 打开榜单", "url": str(list_url)}])

    return rows


__all__ = ["_build_keyboard"]
