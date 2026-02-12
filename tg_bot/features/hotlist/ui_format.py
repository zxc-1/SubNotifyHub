from __future__ import annotations

"""Douban hotlist feature: UI text + subscription flag formatting.

This module is intentionally **pure** (no DB / network / Telegram calls), so it
can be unit-tested in isolation.
"""
from core.logging import get_biz_logger
biz = get_biz_logger(__name__)


import html
from typing import Any, Dict, List, Optional, Tuple

from douban_hotlist.rules import (
    format_auto_rules,
    read_auto_rules,
    read_backfill_cursor,
    read_flags,
    read_page_size,
    read_sub_policy,
    read_top_n,
)

from tg_bot.callbacks.prefixes import CBPrefix


def _mk_a(url: str, text: str) -> str:
    """Build a safe HTML anchor for Telegram (parse_mode=HTML)."""
    u = str(url or "").strip()
    t = str(text or "").strip()
    if not t:
        return ""
    if not u:
        return html.escape(t, quote=False)
    return f"<a href=\"{html.escape(u, quote=True)}\">{html.escape(t, quote=False)}</a>"


def _hotlist_item_icon(list_title_or_key: str) -> str:
    try:
        s0 = str(list_title_or_key or "")
        if "电影" in s0:
            return "🎞️"
        return "🎬"
    except (TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ [热榜UI]榜单图标解析失败：无法根据榜单标题选择合适的图标。"
            "可能原因：输入数据类型错误、字符串转换失败、或属性访问异常。"
            "影响：将使用默认图标 🎬",
            input=list_title_or_key,
            reason=type(e).__name__,
            exc_info=True
        )
        return "🎬"


def _fmt_rating(v: Any) -> str:
    if v is None:
        return ""
    try:
        return f" ⭐{float(v):.1f}"
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ [热榜UI]评分格式化失败：无法将评分值转换为浮点数格式。"
            "可能原因：评分值格式异常、包含非数字字符、或数据类型错误。"
            "影响：将尝试使用字符串格式显示评分",
            value=v,
            reason=type(e).__name__,
            exc_info=True
        )
        s2 = str(v or "").strip()
        return f" ⭐{s2}" if s2 else ""


def _render_hotlist_sub_receipt_text(
    payload: Dict[str, Any],
    *,
    expanded: bool,
    token: str,
) -> tuple[str, Optional[Dict[str, Any]]]:
    """Render the '订阅包含当前' single receipt message with expand/collapse."""

    title = str(payload.get("list_title") or payload.get("list_key") or "")
    list_url = str(payload.get("list_url") or "").strip()
    ts = str(payload.get("ts") or "").strip()
    items = payload.get("items")
    if not isinstance(items, list):
        items = []
    total = len(items)
    icon = _hotlist_item_icon(title)

    lines: List[str] = []
    lines.append("🔥📌 热榜订阅已创建")
    if list_url:
        lines.append(_mk_a(list_url, f"【{title}】"))
    else:
        lines.append(f"【{html.escape(title, quote=False)}】")
    lines.append("")
    if total > 0:
        lines.append(f"📥 包含当前：{total} 条已入队（自动解析 → 自动建订阅）")
    else:
        lines.append("📥 包含当前：当前榜单为空")

    if total > 0:
        lines.append("")
        if expanded:
            lines.append(f"📋 完整榜单（{total}/{total}）")
            for i, it in enumerate(items, start=1):
                if not isinstance(it, dict):
                    continue
                t = str(it.get("title") or "").strip() or f"item {i}"
                u = str(it.get("url") or "").strip()
                lines.append(f"{i}) {icon} {_mk_a(u, t)}{_fmt_rating(it.get('rating'))}")
        else:
            n = min(3, total)
            lines.append(f"👀 预览（{n}/{total}）")
            for i, it in enumerate(items[:n], start=1):
                if not isinstance(it, dict):
                    continue
                t = str(it.get("title") or "").strip() or f"item {i}"
                u = str(it.get("url") or "").strip()
                lines.append(f"{i}) {icon} {_mk_a(u, t)}{_fmt_rating(it.get('rating'))}")
            hidden = max(0, total - n)
            if hidden > 0:
                lines.append(f"… 其余 {hidden} 条（点下方展开）")

    if ts:
        lines.append("")
        lines.append(f"🕒 {html.escape(ts, quote=False)}")

    reply_markup: Optional[Dict[str, Any]] = None
    if total > 3:
        hidden = total - 3
        if expanded:
            reply_markup = {
                "inline_keyboard": [[{"text": "收起", "callback_data": f"{CBPrefix.HOTLIST}col:{token}"}]],
            }
        else:
            reply_markup = {
                "inline_keyboard": [[{"text": f"展开其余 {hidden} 条", "callback_data": f"{CBPrefix.HOTLIST}exp:{token}"}]],
            }

    return "\n".join([x for x in lines if x is not None]), reply_markup


def _read_flags(
    *,
    sub: Optional[Dict[str, Any]],
    chat_type: str,
) -> Tuple[bool, bool, bool, Optional[int], str, str, int, int]:
    """Return subscription UI flags (derived from stored filters).

    Returns:
        (notify_new, notify_auto, auto_create_on, top_n, rules_text, sub_policy, page_size, backfill_cursor)
    """

    filters: Dict[str, Any] = {}
    if isinstance(sub, dict):
        f = sub.get("filters")
        if isinstance(f, dict):
            filters = f

    notify_new, notify_auto, auto_on = read_flags(filters)
    top_n = read_top_n(filters)
    rules = read_auto_rules(filters)
    rules_text = format_auto_rules(rules)
    sub_policy = read_sub_policy(filters)
    page_size = read_page_size(filters)
    backfill_cursor = read_backfill_cursor(filters)
    return notify_new, notify_auto, auto_on, top_n, rules_text, sub_policy, page_size, backfill_cursor


__all__ = [
    "_mk_a",
    "_hotlist_item_icon",
    "_fmt_rating",
    "_render_hotlist_sub_receipt_text",
    "_read_flags",
]
