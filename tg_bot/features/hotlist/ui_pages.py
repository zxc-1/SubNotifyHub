"""Douban hotlist feature: UI pages (rendering into Telegram messages).

This module owns *Telegram I/O* (send/edit messages) and high-level rendering.
Business logic (snapshot conversion / formatting / keyboards) lives in sibling
modules.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from douban_hotlist.client import fetch_text
from douban_hotlist.notify import build_preview_message
from douban_hotlist.parser import parse_hotlist_page
from douban_hotlist.store import (
    count_ignores,
    get_snapshot,
    get_subscription,
)
from douban_hotlist.utils import canonical_list_url, extract_list_key
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_edit_message_kb, tg_send_message_ret
from tg_bot.storage.tables.callback_tokens import put_payload

from .availability import HOTLIST_DISABLED_MESSAGE, is_hotlist_enabled
from .snapshot import items_from_snapshot
from .ui_format import _read_flags
from .ui_keyboard import _build_keyboard

biz = get_biz_logger(__name__)


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_bool_flag(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "y"}:
        return True
    if text in {"0", "false", "no", "off", "n", ""}:
        return False
    return default


def _hotlist_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.HOTLIST)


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
            exc_info=True,
        )
        return int(current_chat_id)


def owner_chat_id(current_chat_id: int) -> int:
    """Public wrapper for resolving the hotlist owner chat id."""

    return _owner_chat_id(current_chat_id)


async def _show_disabled_if_needed(chat_id: int, message_id: Optional[int] = None) -> bool:
    if is_hotlist_enabled():
        return False
    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), HOTLIST_DISABLED_MESSAGE, reply_markup={"inline_keyboard": []})
    else:
        await tg_send_message_ret(chat_id, HOTLIST_DISABLED_MESSAGE)
    return True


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
    notify_new, notify_auto, auto_on, top_n, rules_text, sub_policy, page_size, backfill_cursor = _read_flags(sub=sub, chat_type=chat_type)
    ignore_n = count_ignores(chat_id=owner_id, list_key=list_key)

    async def _render(items: list, title: str, resolved_url: str, note: str = "") -> None:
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
        if note:
            txt += f"\n\n{note}"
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
    except Exception as exc:
        res = None
        biz.warn("热榜预览未能获取最新榜单：将回退到本地快照（如有）", list_key=list_key, exc=exc)
    if res and res.items:
        await _render(list(res.items), str(res.list_title or list_key), str(res.list_url or list_url))
        return
    snapshot = get_snapshot(list_key) or {}
    items = items_from_snapshot(snapshot.get("last_items") or [])
    await _render(items, str(snapshot.get("list_title") or list_key), list_url, "当前榜单暂不可用，显示上次快照。" if items else "")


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
    from datetime import datetime

    from douban_hotlist.rules import format_auto_rules, read_auto_rules

    from .rules_page import HotlistRulesPageState, render_rules_panel_page

    owner_id = _owner_chat_id(chat_id)
    sub = get_subscription(chat_id=owner_id, list_key=list_key)
    filters = (sub or {}).get("filters") if isinstance(sub, dict) else {}
    if not isinstance(filters, dict):
        filters = {}
    rules = read_auto_rules(filters) or {}

    try:
        cur_rating = float(rules.get("min_rating")) if rules.get("min_rating") is not None else None
    except (TypeError, ValueError):
        cur_rating = None
    try:
        cur_atop = int(rules.get("auto_top_n")) if rules.get("auto_top_n") is not None else None
    except (TypeError, ValueError):
        cur_atop = None

    snapshot = get_snapshot(list_key) or {}
    state = HotlistRulesPageState(
        list_title=str(snapshot.get("list_title") or "").strip() or str(list_key),
        list_key=str(list_key),
        cur_rating=cur_rating,
        block_unrated=_parse_bool_flag(rules.get("block_unrated"), default=False),
        cur_atop=cur_atop,
        y_min=rules.get("year_min"),
        y_max=rules.get("year_max"),
        kw_w=list(rules.get("kw_white") or []),
        kw_b=list(rules.get("kw_black") or []),
        tg_w=list(rules.get("tag_white") or []),
        tg_b=list(rules.get("tag_black") or []),
        strict=True if rules.get("strict_meta") is None else _parse_bool_flag(rules.get("strict_meta"), default=True),
        rules_one=format_auto_rules(rules),
        now_ts=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    txt, kb = render_rules_panel_page(state, token=token, page=page)
    await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})


async def render_rules_panel_in_message(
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
    """Public wrapper for rendering the hotlist rules panel into a message."""

    await _render_rules_panel_in_message(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        list_key=list_key,
        list_url=list_url,
        message_id=message_id,
        token=token,
        back_token=back_token,
        page=page,
    )


def is_douban_hotlist_url(url: str) -> bool:
    u = str(url or "").lower()
    return "/subject_collection/" in u and "douban.com" in u


async def show_hotlist_root(*, chat_id: int, user_id: int, chat_type: str, message_id: Optional[int] = None) -> None:
    """/holist 入口：五宫格导航。"""

    if await _show_disabled_if_needed(chat_id, message_id):
        return

    root_payload = {"kind": "root", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or "")}
    root_token = put_payload(root_payload, ttl_sec=3600)
    prefix = _hotlist_cb_prefix()

    txt = "🔥 热榜\n选择功能："

    kb = [
        [
            {"text": "📌 我的榜单", "callback_data": f"{prefix}my:{root_token}"},
            {"text": "🔥 热门榜单", "callback_data": f"{prefix}hot:{root_token}"},
        ],
        [
            {"text": "➕ 订阅", "callback_data": f"{prefix}add:{root_token}"},
            {"text": "🧹 规则", "callback_data": f"{prefix}rulesmenu:{root_token}"},
        ],
        [
            {"text": "⚙️ 配置", "callback_data": f"{prefix}cfg:{root_token}"},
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

    if await _show_disabled_if_needed(chat_id, message_id):
        return

    payload = {"kind": "help", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or "")}
    tok = put_payload(payload, ttl_sec=3600)
    prefix = _hotlist_cb_prefix()

    txt = (
        "➕ 订阅\n"
        "把豆瓣榜单链接（subject_collection）直接发给我，会弹出订阅面板。\n\n"
        "订阅按钮只有两个：\n"
        "• 订阅（追新）：从现在开始只处理后续新上榜条目\n"
        "• 订阅（包含当前）：订阅时按订阅规则额外处理一次当前榜单前 10 名，之后仍然追新\n"
        "已经订阅过的榜单再点订阅不会重置进度和规则。\n"
    )
    kb = [[{"text": "🏠 首页", "callback_data": f"{prefix}root:{tok}"}]]

    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
    else:
        mid = await tg_send_message_ret(chat_id, txt)
        if mid:
            await tg_edit_message_kb(chat_id, int(mid), txt, reply_markup={"inline_keyboard": kb})


async def show_hotlist_config_page(*, chat_id: int, user_id: int, chat_type: str, message_id: Optional[int] = None) -> None:
    """配置页：展示默认值（只读）。"""

    if await _show_disabled_if_needed(chat_id, message_id):
        return

    s = get_settings()
    payload = {"kind": "cfg", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or "")}
    tok = put_payload(payload, ttl_sec=3600)
    prefix = _hotlist_cb_prefix()

    poll_sec = _safe_int(getattr(s, "HOTLIST_POLL_INTERVAL_SEC", 3600) or 3600, 3600)
    auto_on = _parse_bool_flag(getattr(s, "HOTLIST_AUTO_CREATE_SUBS", True), default=True)

    txt = f"⚙️ 配置（只读）\n- 轮询间隔：{poll_sec} 秒\n- 自动建订阅任务：{'开启' if auto_on else '关闭'}\n"
    kb = [[{"text": "🏠 首页", "callback_data": f"{prefix}root:{tok}"}]]

    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
    else:
        mid = await tg_send_message_ret(chat_id, txt)
        if mid:
            await tg_edit_message_kb(chat_id, int(mid), txt, reply_markup={"inline_keyboard": kb})


async def show_hotlist_rules_hint(*, chat_id: int, user_id: int, chat_type: str, message_id: Optional[int] = None) -> None:
    """规则说明页：引导用户从面板进入规则编辑。"""

    if await _show_disabled_if_needed(chat_id, message_id):
        return

    payload = {"kind": "ruleshint", "chat_id": int(chat_id), "user_id": int(user_id), "chat_type": str(chat_type or "")}
    tok = put_payload(payload, ttl_sec=3600)
    prefix = _hotlist_cb_prefix()

    txt = "🧹 规则\n规则用于筛选哪些条目会自动建订阅任务。\n\n打开任意榜单面板 → 点击【规则】即可编辑。\n"
    kb = [[{"text": "🏠 首页", "callback_data": f"{prefix}root:{tok}"}]]

    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
    else:
        mid = await tg_send_message_ret(chat_id, txt)
        if mid:
            await tg_edit_message_kb(chat_id, int(mid), txt, reply_markup={"inline_keyboard": kb})


def _paginate_entries(entries: list[Any], *, page: int, per_page: int = 8) -> tuple[int, int, list[Any]]:
    total = len(entries)
    pages = max(1, (total + per_page - 1) // per_page)
    safe_page = max(0, min(int(page), pages - 1))
    start = safe_page * per_page
    return safe_page, pages, entries[start : start + per_page]


def _menu_token_payload(*, kind: str, chat_id: int, user_id: int, chat_type: str, page: int) -> dict[str, Any]:
    return {
        "kind": kind,
        "chat_id": int(chat_id),
        "user_id": int(user_id),
        "chat_type": str(chat_type or ""),
        "page": int(page),
    }


def _build_hotlist_menu_rows(
    *,
    items: list[Any],
    chat_id: int,
    user_id: int,
    chat_type: str,
    menu_token: str,
) -> list[list[dict[str, Any]]]:
    rows: list[list[dict[str, Any]]] = []
    prefix = _hotlist_cb_prefix()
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
        item_token = put_payload(
            {
                "kind": "hotlist_panel",
                "chat_id": int(chat_id),
                "user_id": int(user_id),
                "chat_type": str(chat_type or ""),
                "list_key": key,
                "list_url": url,
                "menu_token": menu_token,
            },
            ttl_sec=3600,
        )
        rows.append([{"text": f"🔥 {title}", "callback_data": f"{prefix}open:{item_token}"}])
    return rows


def _build_hotlist_menu_navigation(*, payload: dict[str, Any], page: int, pages: int) -> list[dict[str, Any]]:
    nav: list[dict[str, Any]] = []
    prefix = _hotlist_cb_prefix()
    if pages <= 1:
        return nav
    if page > 0:
        prev_token = put_payload({**payload, "page": int(page - 1)}, ttl_sec=3600)
        nav.append({"text": "⬅️ 上一页", "callback_data": f"{prefix}menu:{prev_token}"})
    if page < pages - 1:
        next_token = put_payload({**payload, "page": int(page + 1)}, ttl_sec=3600)
        nav.append({"text": "➡️ 下一页", "callback_data": f"{prefix}menu:{next_token}"})
    return nav


def _build_hotlist_menu_message(*, items: list[Any], page: int, pages: int) -> str:
    lines = ["📌 我的榜单"]
    if pages > 1:
        lines.append(f"第 {page + 1}/{pages} 页")
    if not items:
        lines.append("\n暂无订阅。\n发送豆瓣榜单链接即可订阅。")
    return "\n".join(lines)


async def show_hotlist_menu(*, chat_id: int, user_id: int, chat_type: str, page: int = 0, message_id: Optional[int] = None) -> None:
    """我的榜单：列出已订阅的榜单（分页）。"""

    if await _show_disabled_if_needed(chat_id, message_id):
        return

    from douban_hotlist.store import list_subscriptions

    owner_id = _owner_chat_id(chat_id)
    subs = list_subscriptions(chat_id=owner_id) or []
    page, pages, items = _paginate_entries(subs, page=page)
    payload = _menu_token_payload(kind="menu", chat_id=chat_id, user_id=user_id, chat_type=chat_type, page=page)
    tok = put_payload(payload, ttl_sec=3600)
    prefix = _hotlist_cb_prefix()
    txt = _build_hotlist_menu_message(items=items, page=page, pages=pages)
    kb: List[List[Dict[str, Any]]] = _build_hotlist_menu_rows(
        items=items,
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        menu_token=tok,
    )
    nav = _build_hotlist_menu_navigation(payload=payload, page=page, pages=pages)
    if nav:
        kb.append(nav)
    kb.append(
        [
            {"text": "➕ 订阅说明", "callback_data": f"{prefix}add:{tok}"},
            {"text": "🔥 热门榜单", "callback_data": f"{prefix}builtins:{tok}"},
        ]
    )
    kb.append([{"text": "🏠 首页", "callback_data": f"{prefix}root:{tok}"}])

    if message_id:
        await tg_edit_message_kb(chat_id, int(message_id), txt, reply_markup={"inline_keyboard": kb})
    else:
        mid = await tg_send_message_ret(chat_id, txt)
        if mid:
            await tg_edit_message_kb(chat_id, int(mid), txt, reply_markup={"inline_keyboard": kb})


def _build_builtins_menu_message(*, page: int, pages: int) -> str:
    lines = ["📌 内置常用榜单"]
    if pages > 1:
        lines.append(f"第 {page + 1}/{pages} 页")
    lines.append("\n点下面的按钮即可打开该榜单面板（订阅/历史/规则）。")
    return "\n".join(lines)


def _build_builtin_rows(items: list[Any], *, token: str) -> list[list[dict[str, Any]]]:
    rows: list[list[dict[str, Any]]] = []
    prefix = _hotlist_cb_prefix()
    for item in items:
        key = str((item or {}).get("key") or "").strip()
        title = str((item or {}).get("title") or key)
        if not key:
            continue
        rows.append([{"text": f"🔥 {title}", "callback_data": f"{prefix}bopen:{token}:{key}"}])
    return rows


async def show_hotlist_builtins_menu(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    page: int = 0,
    message_id: Optional[int] = None,
) -> None:
    """内置常用榜单列表（分页）。"""

    if await _show_disabled_if_needed(chat_id, message_id):
        return

    from douban_hotlist.builtins import get_builtin_lists

    presets = list(get_builtin_lists() or [])
    prefix = _hotlist_cb_prefix()
    if not presets:
        menu_tok = put_payload(
            {
                "kind": "menu",
                "chat_id": int(chat_id),
                "user_id": int(user_id),
                "chat_type": str(chat_type or ""),
                "page": 0,
            },
            ttl_sec=3600,
        )
        txt0 = "📌 内置榜单：暂无"
        kb0 = {"inline_keyboard": [[{"text": "⬅️ 返回", "callback_data": f"{prefix}menu:{menu_tok}"}]]}
        if message_id:
            await tg_edit_message_kb(chat_id, int(message_id), txt0, reply_markup=kb0)
        else:
            await tg_send_message_ret(chat_id, txt0, reply_markup=kb0)
        return

    page, pages, items = _paginate_entries(presets, page=page)
    payload = _menu_token_payload(kind="builtins", chat_id=chat_id, user_id=user_id, chat_type=chat_type, page=page)
    tok = put_payload(payload, ttl_sec=3600)
    txt = _build_builtins_menu_message(page=page, pages=pages)
    kb: List[List[Dict[str, Any]]] = _build_builtin_rows(items, token=tok)
    nav = _build_hotlist_menu_navigation(payload=payload, page=page, pages=pages)
    if nav:
        for button in nav:
            button["callback_data"] = button["callback_data"].replace(f"{prefix}menu:", f"{prefix}builtins:")
        kb.append(nav)
    kb.append(
        [
            {"text": "⬅️ 返回我的榜单", "callback_data": f"{prefix}menugoto:{tok}"},
            {"text": "🏠 首页", "callback_data": f"{prefix}root:{tok}"},
        ]
    )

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
    if await _show_disabled_if_needed(chat_id, message_id):
        return

    list_key = extract_list_key(url)
    if not list_key:
        # M11: 链接通过豆瓣榜单判定但无法提取 list_key（畸形/不完整）时给可见提示，
        # 而非静默 return 让用户以为 bot 没反应。
        tip = "⚠️ 无法识别该豆瓣榜单链接，请确认链接完整（需包含 subject_collection / doulist 标识）。"
        if message_id:
            await tg_edit_message_kb(chat_id, int(message_id), tip, reply_markup={"inline_keyboard": []})
        else:
            await tg_send_message_ret(chat_id, tip)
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
            exc_info=True,
        )


__all__ = [
    "_owner_chat_id",
    "_render_hotlist_panel_in_message",
    "_render_rules_panel_in_message",
    "owner_chat_id",
    "render_rules_panel_in_message",
    "is_douban_hotlist_url",
    "show_hotlist_root",
    "show_hotlist_add_help",
    "show_hotlist_config_page",
    "show_hotlist_rules_hint",
    "show_hotlist_menu",
    "show_hotlist_builtins_menu",
    "show_hotlist_preview",
]
