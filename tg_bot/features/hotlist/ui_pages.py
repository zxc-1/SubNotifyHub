from __future__ import annotations

"""Douban hotlist feature: UI pages (rendering into Telegram messages).

This module owns *Telegram I/O* (send/edit messages) and high-level rendering.
Business logic (snapshot conversion / formatting / keyboards) lives in sibling
modules.
"""

import html
from core.logging import get_biz_logger
from typing import Any, Dict, List, Optional

from ports.settings_provider import get_settings

from douban_hotlist.client import fetch_text
from douban_hotlist.notify import build_preview_message
from douban_hotlist.parser import parse_hotlist_page
from douban_hotlist.store import (
    count_ignores,
    get_snapshot,
    get_subscription,
)
from douban_hotlist.utils import canonical_list_url, extract_list_key

from tg_bot.callbacks.prefixes import CBPrefix
from ports.tg_bot_api import tg_edit_message_kb, tg_send_message_ret
from tg_bot.storage.tables.callback_tokens import put_payload

from .snapshot import items_from_snapshot
from .ui_format import _read_flags
from .ui_keyboard import _build_keyboard

biz = get_biz_logger(__name__)


def _owner_chat_id(current_chat_id: int) -> int:
    """All hotlist subscriptions/notifications belong to TG_CHAT_ID (group).

    The panel can be operated from any chat (e.g. private), but the underlying
    subscription/ignore/rule data should always be stored under TG_CHAT_ID.
    """

    try:
        s = get_settings()
        gid = int(getattr(s, "TG_CHAT_ID", 0) or 0)
        return gid if gid else int(current_chat_id)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ [热榜UI]获取群组ID失败：无法从配置中读取 TG_CHAT_ID。"
            "可能原因：配置项不存在、数据类型转换失败、或属性访问异常。"
            "影响：将使用当前会话 ID 作为群组 ID",
            chat_id=current_chat_id,
            reason=type(e).__name__,
            exc_info=True
        )
        return int(current_chat_id)


async def _render_hotlist_panel_in_message(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    list_key: str,
    list_url: str,
    message_id: int,
    token: str,
    back_token: Optional[str] = None,
    view: str = "main",
) -> None:
    """Render the hotlist panel into an existing message."""

    owner_id = _owner_chat_id(chat_id)
    sub = get_subscription(chat_id=owner_id, list_key=list_key)
    subscribed = bool(sub)
    notify_new, notify_auto, auto_on, top_n, rules_text, sub_policy, page_size, backfill_cursor = _read_flags(
        sub=sub, chat_type=chat_type
    )
    ignore_n = count_ignores(chat_id=owner_id, list_key=list_key)

    async def _render(items: list, title: str, resolved_url: str) -> None:
        txt = build_preview_message(
            list_title=title,
            list_url=resolved_url,
            items=list(items or []),
            subscribed=subscribed,
            notify_new_items=notify_new,
            notify_auto_result=notify_auto,
            auto_create_on=auto_on,
            ignore_count=ignore_n,
            top_n=top_n,
            rules_text=rules_text,
            sub_policy=sub_policy,
            page_size=page_size,
            backfill_cursor=backfill_cursor,
        )
        preview_sids = [getattr(it, "subject_id", "") for it in (items or []) if getattr(it, "subject_id", "")]
        kb = _build_keyboard(
            token=token,
            subscribed=subscribed,
            list_url=resolved_url,
            notify_new=notify_new,
            notify_auto=notify_auto,
            auto_create_on=auto_on,
            preview_subject_ids=preview_sids,
            page_size=page_size,
            back_token=back_token,
            view=view,
            sub_policy=sub_policy,
            home_token=token,
        )
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})

    # Fetch + parse the list page, then render preview items.
    try:
        html_txt = await fetch_text(list_url)
        res = parse_hotlist_page(list_url, html_txt)
        await _render(list(res.items or []), str(res.list_title or list_key), str(res.list_url or list_url))
    except Exception:
        biz.detail(
            "ℹ️ [热榜UI]热榜面板渲染失败：无法获取或解析热榜页面。"
            "可能原因：网络连接失败、页面格式变更、解析错误、或 Telegram API 调用失败。"
            "影响：将显示空的热榜预览面板",
            exc_info=True
        )
        # Fallback: still show the panel with an empty preview and hint text.
        await _render([], str(list_key), str(list_url))


async def _render_rules_panel_in_message(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    list_key: str,
    list_url: str,
    message_id: int,
    token: str,
    back_token: Optional[str] = None,
    page: str = "main",
) -> None:
    """Render TG-side rule editor.

    This is a button-driven mini-editor, with optional text input for lists
    (keywords/tags/year range).
    """

    from datetime import datetime

    from douban_hotlist.rules import format_auto_rules, normalize_keywords, read_auto_rules
    from douban_hotlist.store import get_subscription, patch_subscription_filters

    owner_id = _owner_chat_id(chat_id)
    sub = get_subscription(chat_id=owner_id, list_key=list_key)
    f = (sub or {}).get("filters") if isinstance(sub, dict) else {}
    if not isinstance(f, dict):
        f = {}
    rules = read_auto_rules(f) or {}

    # title
    snap = get_snapshot(list_key) or {}
    list_title = str(snap.get("list_title") or "").strip() or str(list_key)

    def _mk(text: str, a: str, val: str = "") -> Dict[str, str]:
        if val:
            return {"text": text, "callback_data": f"{CBPrefix.HOTLIST}{a}:{token}:{val}"}
        return {"text": text, "callback_data": f"{CBPrefix.HOTLIST}{a}:{token}"}

    def _line(k: str, v: str) -> str:
        return f"- {k}：{v}"

    # Read current values
    try:
        cur_rating = float(rules.get("min_rating")) if rules.get("min_rating") is not None else None
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ [热榜UI]评分规则解析失败：无法将最低评分值转换为浮点数。"
            "可能原因：评分值格式异常、包含非数字字符、或数据类型错误。"
            "影响：将使用默认值 None,不进行评分过滤",
            value=rules.get('min_rating'),
            reason=type(e).__name__,
            exc_info=True
        )
        cur_rating = None
    block_unrated = bool(rules.get("block_unrated"))
    try:
        cur_atop = int(rules.get("auto_top_n")) if rules.get("auto_top_n") is not None else None
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ TopN 规则解析失败：无法将 auto_top_n 值转换为整数。"
            "可能原因：配置值格式异常或为空。"
            "影响：将使用默认值（无限制），不影响其他规则",
            value=rules.get('auto_top_n'),
            reason=type(e).__name__,
        )
        cur_atop = None
    y_min = rules.get("year_min")
    y_max = rules.get("year_max")
    kw_w = list(rules.get("kw_white") or [])
    kw_b = list(rules.get("kw_black") or [])
    tg_w = list(rules.get("tag_white") or [])
    tg_b = list(rules.get("tag_black") or [])
    strict_meta = rules.get("strict_meta")
    strict = True if strict_meta is None else bool(strict_meta)

    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rules_one = format_auto_rules(rules)

    # ---------------- page: main ----------------
    p = str(page or "main").strip().lower()
    if p not in ("main", "rating", "year", "kw", "tag", "top", "meta"):
        p = "main"

    if p == "main":
        lines: List[str] = []
        lines.append(f"🧹 订阅规则｜{html.escape(list_title, quote=False)}")
        lines.append(f"{html.escape(list_key, quote=False)}")
        lines.append("")
        lines.append(f"当前：{html.escape(rules_one or '无', quote=False)}")
        lines.append("（用于筛选哪些条目会自动建订阅任务）")
        lines.append("")

        # detail lines (more scannable than the one-liner)
        if cur_rating is None:
            lines.append(_line("评分", "不限"))
        else:
            lines.append(_line("评分", f"≥{cur_rating:.1f}（无评分{'拦截' if block_unrated else '放行'}）"))
        if y_min is None and y_max is None:
            lines.append(_line("年份", "不限"))
        else:
            if y_min is not None and y_max is not None:
                lines.append(_line("年份", f"{int(y_min)}-{int(y_max)}"))
            elif y_min is not None:
                lines.append(_line("年份", f"≥{int(y_min)}"))
            else:
                lines.append(_line("年份", f"≤{int(y_max)}"))
        lines.append(_line("关键词白", ("，".join(kw_w[:8]) + ("…" if len(kw_w) > 8 else "")) if kw_w else "无"))
        lines.append(_line("关键词黑", ("，".join(kw_b[:8]) + ("…" if len(kw_b) > 8 else "")) if kw_b else "无"))
        lines.append(_line("类型白", ("，".join(tg_w[:8]) + ("…" if len(tg_w) > 8 else "")) if tg_w else "无"))
        lines.append(_line("类型黑", ("，".join(tg_b[:8]) + ("…" if len(tg_b) > 8 else "")) if tg_b else "无"))
        lines.append(_line("Top", ("不限" if not cur_atop else f"仅前 {int(cur_atop)} 名")))
        lines.append(_line("缺元数据", ("拦截" if strict else "放行")))
        lines.append("")
        lines.append(f"🕒 {now_ts}")
        txt = "\n".join(lines)

        kb: List[List[Dict[str, Any]]] = []
        kb.append([
            _mk("⭐ 评分", "rpage", "rating"),
            _mk("📅 年份", "rpage", "year"),
            _mk("🔤 关键词", "rpage", "kw"),
        ])
        kb.append([
            _mk("🏷️ 类型", "rpage", "tag"),
            _mk("🔝 Top", "rpage", "top"),
            _mk("⚠️ 元数据", "rpage", "meta"),
        ])
        kb.append([
            _mk("🧹 清空规则", "ruleclear"),
            _mk("⬅️ 返回面板", "main"),
        ])
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
        return

    # ---------------- page: rating ----------------
    if p == "rating":
        cur = "不限" if cur_rating is None else f"≥{cur_rating:.1f}"
        block = "拦截" if block_unrated else "放行"
        lines = [
            f"⭐ 评分规则｜{html.escape(list_title, quote=False)}",
            "",
            f"当前：{html.escape(cur, quote=False)}；无评分：{html.escape(block, quote=False)}",
            "",
            "点击按钮设置：",
        ]
        txt = "\n".join(lines)

        def _btn(v: Optional[float]) -> Dict[str, str]:
            if v is None:
                mark = " ✅" if cur_rating is None else ""
                return _mk(f"不限{mark}", "rset", "min_rating=")
            mark = " ✅" if cur_rating is not None and abs(cur_rating - v) < 1e-6 else ""
            return _mk(f"≥{v:.1f}{mark}", "rset", f"min_rating={v:.1f}")

        kb = [
            [_btn(None), _btn(6.0), _btn(7.0)],
            [_btn(8.0), _btn(8.5), _btn(9.0)],
            [_mk(f"无评分：{'拦截 ✅' if block_unrated else '放行 ✅'}", "rtoggle", "block_unrated")],
            [_mk("⬅️ 返回", "rpage", "main")],
        ]
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
        return

    # ---------------- page: year ----------------
    if p == "year":
        ytxt = "不限" if y_min is None and y_max is None else (
            f"{int(y_min)}-{int(y_max)}" if y_min is not None and y_max is not None else (
                f"≥{int(y_min)}" if y_min is not None else f"≤{int(y_max)}"
            )
        )
        lines = [
            f"📅 年份规则｜{html.escape(list_title, quote=False)}",
            "",
            f"当前：{html.escape(ytxt, quote=False)}",
            "",
            "点击按钮设置：",
        ]
        txt = "\n".join(lines)

        def _btn(v: Optional[int], which: str) -> Dict[str, str]:
            if v is None:
                cur_none = (y_min is None) if which == "min" else (y_max is None)
                mark = " ✅" if cur_none else ""
                return _mk(f"不限{mark}", "rset", f"year_{which}=")
            curv = y_min if which == "min" else y_max
            mark = " ✅" if curv is not None and int(curv) == int(v) else ""
            return _mk(f"{int(v)}{mark}", "rset", f"year_{which}={int(v)}")

        kb: List[List[Dict[str, Any]]] = []
        kb.append([_mk("清空年份", "rset", "year_min=;year_max=")])
        kb.append([_btn(2000, "min"), _btn(2010, "min"), _btn(2015, "min")])
        kb.append([_btn(2018, "min"), _btn(2020, "min"), _btn(2022, "min")])
        kb.append([_btn(2023, "min"), _btn(2024, "min"), _btn(2025, "min")])
        kb.append([_mk("⬅️ 返回", "rpage", "main")])
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
        return

    # ---------------- page: kw ----------------
    if p == "kw":
        lines = [
            f"🔤 关键词规则｜{html.escape(list_title, quote=False)}",
            "",
            f"白：{html.escape('，'.join(kw_w) if kw_w else '无', quote=False)}",
            f"黑：{html.escape('，'.join(kw_b) if kw_b else '无', quote=False)}",
            "",
            "说明：输入文本来设置（逗号/空格分隔）。",
        ]
        txt = "\n".join(lines)
        kb = [
            [_mk("清空白", "rset", "kw_white="), _mk("清空黑", "rset", "kw_black=")],
            [_mk("⬅️ 返回", "rpage", "main")],
        ]
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
        return

    # ---------------- page: tag ----------------
    if p == "tag":
        lines = [
            f"🏷️ 类型规则｜{html.escape(list_title, quote=False)}",
            "",
            f"白：{html.escape('，'.join(tg_w) if tg_w else '无', quote=False)}",
            f"黑：{html.escape('，'.join(tg_b) if tg_b else '无', quote=False)}",
            "",
            "说明：输入文本来设置（逗号/空格分隔）。",
        ]
        txt = "\n".join(lines)
        kb = [
            [_mk("清空白", "rset", "tag_white="), _mk("清空黑", "rset", "tag_black=")],
            [_mk("⬅️ 返回", "rpage", "main")],
        ]
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
        return

    # ---------------- page: top ----------------
    if p == "top":
        cur = "不限" if not cur_atop else f"仅前 {int(cur_atop)} 名"
        lines = [
            f"🔝 Top 规则｜{html.escape(list_title, quote=False)}",
            "",
            f"当前：{html.escape(cur, quote=False)}",
            "",
            "点击按钮设置：",
        ]
        txt = "\n".join(lines)

        def _btn(n: Optional[int]) -> Dict[str, str]:
            if not n:
                mark = " ✅" if not cur_atop else ""
                return _mk(f"不限{mark}", "rset", "auto_top_n=")
            mark = " ✅" if cur_atop == int(n) else ""
            return _mk(f"前 {int(n)} 名{mark}", "rset", f"auto_top_n={int(n)}")

        kb: List[List[Dict[str, Any]]] = []
        kb.append([_btn(None), _btn(10), _btn(20)])
        kb.append([_btn(50), _btn(100)])
        kb.append([_mk("⬅️ 返回", "rpage", "main")])
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
        return

    # ---------------- page: meta ----------------
    if p == "meta":
        cur = "拦截" if strict else "放行"
        lines = [
            f"⚠️ 缺元数据策略｜{html.escape(list_title, quote=False)}",
            "",
            f"当前：缺 year/tags/media 时 → {html.escape(cur, quote=False)}",
            "",
            "说明：当你启用了 年份/类型/电影-剧集 等需要条目元数据的规则时，"
            "有些条目可能抓不到元数据。\n"
            "- 拦截：更保守，避免误建\n"
            "- 放行：更宽松，避免漏建",
        ]
        txt = "\n".join(lines)
        kb = [
            [_mk(f"缺元数据：{'拦截 ✅' if strict else '放行 ✅'}", "rtoggle", "strict_meta")],
            [_mk("⬅️ 返回", "rpage", "main")],
        ]
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
        return


def is_douban_hotlist_url(url: str) -> bool:
    u = str(url or "").lower()
    return "/subject_collection/" in u and "douban.com" in u


async def show_hotlist_root(*, chat_id: int, user_id: int, chat_type: str, message_id: Optional[int] = None) -> None:
    """/holist 入口：五宫格导航。"""

    root_payload = {"kind": "root", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or "")}
    root_token = put_payload(root_payload, ttl_sec=3600)

    txt = "🔥 热榜\n选择功能："

    kb = [
        [
            {"text": "📌 我的榜单", "callback_data": f"{CBPrefix.HOTLIST}my:{root_token}"},
            {"text": "🔥 热门榜单", "callback_data": f"{CBPrefix.HOTLIST}hot:{root_token}"},
        ],
        [
            {"text": "➕ 订阅", "callback_data": f"{CBPrefix.HOTLIST}add:{root_token}"},
            {"text": "🧹 规则", "callback_data": f"{CBPrefix.HOTLIST}rulesmenu:{root_token}"},
        ],
        [
            {"text": "⚙️ 配置", "callback_data": f"{CBPrefix.HOTLIST}cfg:{root_token}"},
        ],
    ]

    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
    else:
        mid = await tg_send_message_ret(chat_id, txt)
        if mid:
            await tg_edit_message_kb(chat_id, int(mid), txt, reply_markup={"inline_keyboard": kb})


async def show_hotlist_add_help(*, chat_id: int, user_id: int, chat_type: str, message_id: Optional[int] = None) -> None:
    """订阅说明页（订阅默认追新，历史在更多）。"""

    payload = {"kind": "help", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or "")}
    tok = put_payload(payload, ttl_sec=3600)

    txt = (
        "➕ 订阅\n"
        "把豆瓣榜单链接（subject_collection）直接发给我，会弹出订阅面板。\n\n"
        "订阅按钮只有两个：\n"
        "• 订阅（追新）：从现在开始只处理后续新上榜条目\n"
        "• 订阅（包含当前）：订阅时额外处理一次当前榜单（默认 10 条），之后仍然追新\n"
    )
    kb = [[{"text": "🏠 首页", "callback_data": f"{CBPrefix.HOTLIST}root:{tok}"}]]

    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
    else:
        mid = await tg_send_message_ret(chat_id, txt)
        if mid:
            await tg_edit_message_kb(chat_id, int(mid), txt, reply_markup={"inline_keyboard": kb})


async def show_hotlist_config_page(*, chat_id: int, user_id: int, chat_type: str, message_id: Optional[int] = None) -> None:
    """配置页：展示默认值（只读）。"""

    s = get_settings()
    payload = {"kind": "cfg", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or "")}
    tok = put_payload(payload, ttl_sec=3600)

    poll_sec = int(getattr(s, "HOTLIST_POLL_INTERVAL_SEC", 3600) or 3600)
    auto_on = bool(getattr(s, "HOTLIST_AUTO_CREATE_SUBS", True))

    txt = (
        "⚙️ 配置（只读）\n"
        f"- 轮询间隔：{poll_sec} 秒\n"
        f"- 自动建订阅任务：{'开启' if auto_on else '关闭'}\n"
    )
    kb = [[{"text": "🏠 首页", "callback_data": f"{CBPrefix.HOTLIST}root:{tok}"}]]

    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
    else:
        mid = await tg_send_message_ret(chat_id, txt)
        if mid:
            await tg_edit_message_kb(chat_id, int(mid), txt, reply_markup={"inline_keyboard": kb})


async def show_hotlist_rules_hint(*, chat_id: int, user_id: int, chat_type: str, message_id: Optional[int] = None) -> None:
    """规则说明页：引导用户从面板进入规则编辑。"""

    payload = {"kind": "ruleshint", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or "")}
    tok = put_payload(payload, ttl_sec=3600)

    txt = (
        "🧹 规则\n"
        "规则用于筛选哪些条目会自动建订阅任务。\n\n"
        "打开任意榜单面板 → 点击【规则】即可编辑。\n"
    )
    kb = [[{"text": "🏠 首页", "callback_data": f"{CBPrefix.HOTLIST}root:{tok}"}]]

    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
    else:
        mid = await tg_send_message_ret(chat_id, txt)
        if mid:
            await tg_edit_message_kb(chat_id, int(mid), txt, reply_markup={"inline_keyboard": kb})


async def show_hotlist_menu(*, chat_id: int, user_id: int, chat_type: str, page: int = 0, message_id: Optional[int] = None) -> None:
    """我的榜单：列出已订阅的榜单（分页）。"""

    from douban_hotlist.store import list_subscriptions

    owner_id = _owner_chat_id(chat_id)
    subs = list_subscriptions(chat_id=owner_id) or []

    per_page = 8
    total = len(subs)
    pages = max(1, (total + per_page - 1) // per_page)
    if page < 0:
        page = 0
    if page >= pages:
        page = pages - 1
    start = page * per_page
    items = subs[start : start + per_page]

    payload = {"kind": "menu", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or ""), "page": int(page)}
    tok = put_payload(payload, ttl_sec=3600)

    lines: List[str] = []
    lines.append("📌 我的榜单")
    if pages > 1:
        lines.append(f"第 {page+1}/{pages} 页")
    if not items:
        lines.append("\n暂无订阅。\n发送豆瓣榜单链接即可订阅。")
    txt = "\n".join(lines)

    kb: List[List[Dict[str, Any]]] = []
    for sub in items:
        if not isinstance(sub, dict):
            continue
        key = str(sub.get("list_key") or "").strip()
        url = str(sub.get("list_url") or "").strip() or canonical_list_url(key)
        if not key:
            continue
        title = str(sub.get("list_title") or "").strip()
        if not title:
            snap = get_snapshot(key) or {}
            title = str(snap.get("list_title") or "").strip() or key
        item_payload = {"kind": "hotlist_panel", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or ""), "list_key": key, "list_url": url, "menu_token": tok}
        item_tok = put_payload(item_payload, ttl_sec=3600)
        kb.append([
            {"text": f"🔥 {title}", "callback_data": f"{CBPrefix.HOTLIST}open:{item_tok}"},
        ])

    nav: List[Dict[str, Any]] = []
    if pages > 1:
        if page > 0:
            prev_tok = put_payload({**payload, "page": int(page - 1)}, ttl_sec=3600)
            nav.append({"text": "⬅️ 上一页", "callback_data": f"{CBPrefix.HOTLIST}menu:{prev_tok}"})
        if page < pages - 1:
            next_tok = put_payload({**payload, "page": int(page + 1)}, ttl_sec=3600)
            nav.append({"text": "➡️ 下一页", "callback_data": f"{CBPrefix.HOTLIST}menu:{next_tok}"})
    if nav:
        kb.append(nav)

    kb.append([
        {"text": "➕ 订阅说明", "callback_data": f"{CBPrefix.HOTLIST}add:{tok}"},
        {"text": "🔥 热门榜单", "callback_data": f"{CBPrefix.HOTLIST}builtins:{tok}"},
    ])
    kb.append([
        {"text": "🏠 首页", "callback_data": f"{CBPrefix.HOTLIST}root:{tok}"},
    ])

    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
    else:
        mid = await tg_send_message_ret(chat_id, txt)
        if mid:
            await tg_edit_message_kb(chat_id, int(mid), txt, reply_markup={"inline_keyboard": kb})


async def show_hotlist_builtins_menu(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    page: int = 0,
    message_id: Optional[int] = None,
) -> None:
    """内置常用榜单列表（分页）。"""

    from douban_hotlist.builtins import get_builtin_lists

    presets = list(get_builtin_lists() or [])
    if not presets:
        menu_tok = put_payload(
            {"kind": "menu", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or ""), "page": 0},
            ttl_sec=3600,
        )
        txt0 = "📌 内置榜单：暂无"
        kb0 = {"inline_keyboard": [[{"text": "⬅️ 返回", "callback_data": f"{CBPrefix.HOTLIST}menu:{menu_tok}"}]]}
        if message_id:
            await tg_edit_message_kb(chat_id, int(message_id), txt0, reply_markup=kb0)
        else:
            await tg_send_message_ret(chat_id, txt0, reply_markup=kb0)
        return

    per_page = 8
    total = len(presets)
    pages = max(1, (total + per_page - 1) // per_page)
    if page < 0:
        page = 0
    if page >= pages:
        page = pages - 1
    start = page * per_page
    items = presets[start : start + per_page]

    payload = {"kind": "builtins", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or ""), "page": int(page)}
    tok = put_payload(payload, ttl_sec=3600)

    lines: List[str] = []
    lines.append("📌 内置常用榜单")
    if pages > 1:
        lines.append(f"第 {page+1}/{pages} 页")
    lines.append("\n点下面的按钮即可打开该榜单面板（订阅/历史/规则）。")
    txt = "\n".join(lines)

    kb: List[List[Dict[str, Any]]] = []
    for it in items:
        key = str((it or {}).get("key") or "").strip()
        title = str((it or {}).get("title") or key)
        if not key:
            continue
        kb.append([
            {"text": f"🔥 {title}", "callback_data": f"{CBPrefix.HOTLIST}bopen:{tok}:{key}"},
        ])

    nav: List[Dict[str, Any]] = []
    if pages > 1:
        if page > 0:
            prev_tok = put_payload({**payload, "page": int(page - 1)}, ttl_sec=3600)
            nav.append({"text": "⬅️ 上一页", "callback_data": f"{CBPrefix.HOTLIST}builtins:{prev_tok}"})
        if page < pages - 1:
            next_tok = put_payload({**payload, "page": int(page + 1)}, ttl_sec=3600)
            nav.append({"text": "➡️ 下一页", "callback_data": f"{CBPrefix.HOTLIST}builtins:{next_tok}"})
    if nav:
        kb.append(nav)

    kb.append([
        {"text": "⬅️ 返回我的榜单", "callback_data": f"{CBPrefix.HOTLIST}menugoto:{tok}"},
        {"text": "🏠 首页", "callback_data": f"{CBPrefix.HOTLIST}root:{tok}"},
    ])

    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
    else:
        mid = await tg_send_message_ret(chat_id, txt)
        if mid:
            await tg_edit_message_kb(chat_id, mid, txt, reply_markup={"inline_keyboard": kb})


async def show_hotlist_preview(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    url: str,
    message_id: Optional[int] = None,
) -> None:
    list_key = extract_list_key(url)
    if not list_key:
        return

    list_url = canonical_list_url(list_key)

    # When called from a button (e.g. builtins), we render into the same message.
    # When called from a plain text link, we send a new message then edit it.
    msg_id: Optional[int] = int(message_id) if message_id else None
    if msg_id:
        await tg_edit_message_kb(chat_id, msg_id, "⏳ 正在解析榜单预览…", reply_markup={"inline_keyboard": []})
    else:
        msg_id = await tg_send_message_ret(chat_id, "⏳ 正在解析榜单预览…")
        if not msg_id:
            return

    payload = {
        "chat_id": int(chat_id),
        "user_id": int(user_id),
        "list_key": str(list_key),
        "list_url": str(list_url),
        "chat_type": str(chat_type or ""),
    }
    token = put_payload(payload, ttl_sec=3600)

    try:
        await _render_hotlist_panel_in_message(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            list_key=str(list_key),
            list_url=str(list_url),
            message_id=int(msg_id),
            token=str(token),
            back_token=None,
        )
    except Exception:
        biz.detail(
            "ℹ️ [热榜UI]热榜预览失败：无法渲染热榜预览面板。"
            "可能原因：网络连接失败、页面解析错误、Telegram API 调用失败、或数据格式异常。"
            "影响：用户将无法看到热榜预览",
            exc_info=True
        )


__all__ = [
    "_owner_chat_id",
    "_render_hotlist_panel_in_message",
    "_render_rules_panel_in_message",
    "is_douban_hotlist_url",
    "show_hotlist_root",
    "show_hotlist_add_help",
    "show_hotlist_config_page",
    "show_hotlist_rules_hint",
    "show_hotlist_menu",
    "show_hotlist_builtins_menu",
    "show_hotlist_preview",
]
