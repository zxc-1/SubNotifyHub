"""Structured callback flow for douban hotlist buttons."""

from __future__ import annotations

import html
from dataclasses import dataclass
from importlib import import_module
from types import ModuleType
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from douban_hotlist.client import fetch_text
from douban_hotlist.config_state import CONFIG_WRITE_ERRORS, SubscriptionNotFoundError
from douban_hotlist.models import HotlistItem
from douban_hotlist.notify import build_preview_message
from douban_hotlist.parser import parse_hotlist_page
from douban_hotlist.store import (
    add_ignore,
    count_ignores,
    create_subscription,
    delete_subscription,
    get_snapshot,
    get_subscription,
    patch_subscription_filters,
)
from douban_hotlist.utils import canonical_list_url, extract_subject_id
from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb, tg_send_message
from tg_bot.storage.tables.callback_tokens import get_payload, put_payload

from .availability import HOTLIST_DISABLED_MESSAGE, is_hotlist_enabled
from .rule_logic import apply_rule_assignment, clear_rule_field, toggle_rule_flag
from .snapshot import items_from_snapshot
from .ui_format import _read_flags, _render_hotlist_sub_receipt_text
from .ui_keyboard import _build_keyboard
from .ui_pages import (
    _owner_chat_id,
    _render_hotlist_panel_in_message,
    _render_rules_panel_in_message,
    show_hotlist_add_help,
    show_hotlist_builtins_menu,
    show_hotlist_config_page,
    show_hotlist_menu,
    show_hotlist_preview,
    show_hotlist_root,
    show_hotlist_rules_hint,
)

biz = get_biz_logger(__name__)


def _hotlist_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.HOTLIST)


def _pending_rule_input_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.pending_rule_input")


def _upsert_pending_rule_input(**kwargs: Any) -> None:
    _pending_rule_input_module().upsert_pending_rule_input(**kwargs)


@dataclass(slots=True)
class HotlistAction:
    name: str
    arg: str = ""


@dataclass(slots=True)
class HotlistCallbackContext:
    cb_id: str
    chat_id: int
    user_id: int
    message_id: int
    token: str
    action: HotlistAction
    view: str
    chat_type: str = ""


@dataclass(slots=True)
class HotlistViewState:
    owner_id: int
    chat_type: str
    list_key: str
    list_url: str
    panel_back_token: str | None
    token: str
    view: str
    rules_version: int | None = None
    generation: str | None = None


def _default_mode(chat_type: str) -> str:
    return "incremental"


def parse_hotlist_callback(cb: Dict[str, Any]) -> HotlistCallbackContext | None:
    try:
        data = str(cb.get("data") or "")
        cb_id = str(cb.get("id") or "")
        msg = cb.get("message") or {}
        chat = msg.get("chat") or {}
        from_user = cb.get("from") or {}
        chat_id = int(chat.get("id") or 0)
        user_id = int(from_user.get("id") or 0)
        message_id = int(msg.get("message_id") or 0)
    except (KeyError, TypeError, ValueError) as exc:
        biz.detail(
            "ℹ️ [热榜回调]解析回调参数失败：无法从回调数据中提取必要的参数。"
            "可能原因：回调数据格式不符合预期、数据类型转换失败、或数据被截断。"
            "影响：用户点击热榜按钮后无法执行操作",
            reason=type(exc).__name__,
        )
        return None

    prefix = _hotlist_cb_prefix()
    if not data.startswith(prefix):
        return None
    rest = data[len(prefix) :]
    parts = rest.split(":")
    if len(parts) < 2:
        return HotlistCallbackContext(
            cb_id=cb_id,
            chat_id=chat_id,
            user_id=user_id,
            message_id=message_id,
            token="",
            action=HotlistAction(name="invalid"),
            view="main",
        )

    args = [str(item or "").strip() for item in parts[2:]] if len(parts) >= 3 else []
    view = "main"
    if args and args[-1].startswith("v="):
        view = str(args[-1].split("=", 1)[1] or "").strip().lower() or "main"
        args = args[:-1]
    if view not in {"main", "more"}:
        view = "main"
    return HotlistCallbackContext(
        cb_id=cb_id,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        token=str(parts[1] or "").strip(),
        action=HotlistAction(name=str(parts[0] or "").strip().lower(), arg=(args[0] if args else "")),
        view=view,
    )


async def load_and_validate_hotlist_payload(ctx: HotlistCallbackContext) -> dict[str, Any] | None:
    if ctx.action.name == "invalid":
        await tg_answer_callback(ctx.cb_id, "参数错误")
        return None
    payload = get_payload(ctx.token)
    if not payload or not isinstance(payload, dict):
        await tg_answer_callback(ctx.cb_id, "已过期，请重新发送榜单链接")
        return None
    if int(payload.get("chat_id") or 0) != ctx.chat_id:
        await tg_answer_callback(ctx.cb_id, "已过期，请重新发送榜单链接")
        return None
    if int(payload.get("user_id") or 0) not in (0, ctx.user_id):
        await tg_answer_callback(ctx.cb_id, "无权限")
        return None
    ctx.chat_type = str(payload.get("chat_type") or "")
    return payload


async def handle_receipt_toggle(ctx: HotlistCallbackContext, payload: dict[str, Any]) -> bool:
    if str(payload.get("kind") or "").strip() != "hotlist_sub_receipt" or ctx.action.name not in {"exp", "col"}:
        return False
    try:
        expanded = ctx.action.name == "exp"
        text, reply_markup = _render_hotlist_sub_receipt_text(payload, expanded=expanded, token=ctx.token)
        await tg_answer_callback(ctx.cb_id, "…")
        await tg_edit_message_kb(ctx.chat_id, ctx.message_id, text, reply_markup=(reply_markup or {"inline_keyboard": []}))
    except Exception:
        biz.detail(
            "ℹ️ [热榜回调]热榜收据展开/折叠失败：无法更新订阅收据消息的显示状态。"
            "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
            "影响：用户无法展开或折叠订阅详情,但不影响订阅本身",
            exc_info=True,
        )
        await tg_answer_callback(ctx.cb_id, "操作失败")
    return True


async def route_menu_action(ctx: HotlistCallbackContext, payload: dict[str, Any]) -> bool:
    action = ctx.action.name
    if action in {"root", "home"}:
        await tg_answer_callback(ctx.cb_id, "…")
        await show_hotlist_root(chat_id=ctx.chat_id, user_id=ctx.user_id, chat_type=ctx.chat_type, message_id=ctx.message_id or None)
        return True
    if action == "my":
        await tg_answer_callback(ctx.cb_id, "…")
        await show_hotlist_menu(chat_id=ctx.chat_id, user_id=ctx.user_id, chat_type=ctx.chat_type, page=0, message_id=ctx.message_id or None)
        return True
    if action == "hot":
        await tg_answer_callback(ctx.cb_id, "…")
        await show_hotlist_builtins_menu(chat_id=ctx.chat_id, user_id=ctx.user_id, chat_type=ctx.chat_type, page=0, message_id=ctx.message_id or None)
        return True
    if action in {"add", "how", "howto"}:
        await tg_answer_callback(ctx.cb_id, "…")
        await show_hotlist_add_help(chat_id=ctx.chat_id, user_id=ctx.user_id, chat_type=ctx.chat_type, message_id=ctx.message_id or None)
        return True
    if action == "cfg":
        await tg_answer_callback(ctx.cb_id, "…")
        await show_hotlist_config_page(chat_id=ctx.chat_id, user_id=ctx.user_id, chat_type=ctx.chat_type, message_id=ctx.message_id or None)
        return True
    if action == "rulesmenu":
        await tg_answer_callback(ctx.cb_id, "…")
        await show_hotlist_rules_hint(chat_id=ctx.chat_id, user_id=ctx.user_id, chat_type=ctx.chat_type, message_id=ctx.message_id or None)
        return True
    if action == "menu":
        await tg_answer_callback(ctx.cb_id, "…")
        await show_hotlist_menu(
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            chat_type=ctx.chat_type,
            page=int(payload.get("page") or 0),
            message_id=ctx.message_id or None,
        )
        return True
    if action in {"builtins", "builtinsgoto"}:
        await tg_answer_callback(ctx.cb_id, "…")
        await show_hotlist_builtins_menu(
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            chat_type=ctx.chat_type,
            page=int(payload.get("page") or 0),
            message_id=ctx.message_id or None,
        )
        return True
    if action == "menugoto":
        await tg_answer_callback(ctx.cb_id, "…")
        await show_hotlist_menu(chat_id=ctx.chat_id, user_id=ctx.user_id, chat_type=ctx.chat_type, page=0, message_id=ctx.message_id or None)
        return True
    if action == "bopen":
        await tg_answer_callback(ctx.cb_id, "…")
        return await _open_builtin_panel(ctx)
    if action == "open" and (not str(payload.get("list_key") or "").strip()) and str(ctx.action.arg or "").strip():
        await tg_answer_callback(ctx.cb_id, "…")
        await _open_panel_from_menu_token(ctx, payload)
        return True
    return False


async def _open_builtin_panel(ctx: HotlistCallbackContext) -> bool:
    from douban_hotlist.builtins import get_builtin_lists

    key = str(ctx.action.arg or "").strip()
    if not key:
        return True
    url = ""
    for item in get_builtin_lists() or []:
        if str((item or {}).get("key") or "").strip() == key:
            url = str((item or {}).get("url") or "")
            break
    if not url:
        await tg_answer_callback(ctx.cb_id, "未找到该内置榜单")
        return True
    await show_hotlist_preview(
        chat_id=ctx.chat_id,
        user_id=ctx.user_id,
        chat_type=ctx.chat_type,
        url=url,
        message_id=ctx.message_id or None,
    )
    return True


async def _open_panel_from_menu_token(ctx: HotlistCallbackContext, payload: dict[str, Any]) -> None:
    key = str(ctx.action.arg or "").strip()
    owner_id = _owner_chat_id(ctx.chat_id)
    try:
        sub = get_subscription(chat_id=owner_id, list_key=key) or {}
        url = str(sub.get("list_url") or "").strip() if isinstance(sub, dict) else ""
    except (RuntimeError, TypeError, ValueError):
        url = ""
    if not url:
        url = canonical_list_url(key)
    panel_token = put_payload(
        {
            "kind": "hotlist_panel",
            "chat_id": int(ctx.chat_id),
            "user_id": int(ctx.user_id),
            "chat_type": str(payload.get("chat_type") or ""),
            "list_key": key,
            "list_url": url,
            "menu_token": ctx.token,
        },
        ttl_sec=3600,
    )
    await _render_hotlist_panel_in_message(
        chat_id=ctx.chat_id,
        user_id=ctx.user_id,
        chat_type=str(payload.get("chat_type") or ""),
        list_key=key,
        list_url=url,
        message_id=ctx.message_id,
        token=panel_token,
        back_token=ctx.token,
        view="main",
    )


def _build_view_state(ctx: HotlistCallbackContext, payload: dict[str, Any]) -> HotlistViewState:
    list_key = str(payload.get("list_key") or "")
    return HotlistViewState(
        owner_id=_owner_chat_id(ctx.chat_id),
        chat_type=str(payload.get("chat_type") or ""),
        list_key=list_key,
        list_url=str(payload.get("list_url") or "") or canonical_list_url(list_key),
        panel_back_token=str(payload.get("menu_token") or "") or None,
        token=ctx.token,
        view=ctx.view,
    )


async def _render_panel(
    ctx: HotlistCallbackContext,
    view_state: HotlistViewState,
    *,
    use_network: bool,
    note: str = "",
    view_override: Optional[str] = None,
) -> None:
    view = str(view_override or view_state.view or "main").lower()
    if view not in {"main", "more"}:
        view = "main"

    sub = get_subscription(chat_id=view_state.owner_id, list_key=view_state.list_key)
    subscribed = bool(sub)
    notify_new, notify_auto, auto_on, top_n, rules_text, sub_policy, page_size, backfill_cursor = _read_flags(sub=sub, chat_type=view_state.chat_type)
    ignore_count = count_ignores(chat_id=view_state.owner_id, list_key=view_state.list_key)
    title = view_state.list_key
    resolved_url = view_state.list_url
    items: List[HotlistItem] = []
    snapshot = get_snapshot(view_state.list_key) or {}
    title = str(snapshot.get("list_title") or title)
    items = items_from_snapshot(snapshot.get("last_items") or [])

    if use_network:
        try:
            html_text = await fetch_text(view_state.list_url)
            parsed = parse_hotlist_page(view_state.list_url, html_text)
            title = str(parsed.list_title or title)
            resolved_url = str(parsed.list_url or resolved_url)
            items = list(parsed.items or [])
        except Exception as exc:
            biz.warn_once("热榜网络刷新失败，回退到快照。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
            if not note:
                note = str(snapshot.get("last_error_reason") or "") or "解析失败，可稍后再试（或检查代理）"

    text = build_preview_message(
        list_title=title,
        list_url=resolved_url,
        items=list(items or []),
        subscribed=subscribed,
        notify_new_items=bool(notify_new),
        notify_auto_result=bool(notify_auto),
        auto_create_on=bool(auto_on),
        ignore_count=ignore_count,
        top_n=top_n,
        rules_text=rules_text,
        sub_policy=sub_policy,
        page_size=page_size,
        backfill_cursor=backfill_cursor,
    )
    if note:
        text = f"{text}\n\n{html.escape(str(note), quote=False)}"

    preview_sids = [getattr(item, "subject_id", "") for item in (items or []) if getattr(item, "subject_id", "")]
    keyboard = _build_keyboard(
        token=view_state.token,
        subscribed=subscribed,
        list_url=resolved_url,
        notify_new=bool(notify_new),
        notify_auto=bool(notify_auto),
        auto_create_on=bool(auto_on),
        preview_subject_ids=preview_sids,
        page_size=page_size,
        back_token=view_state.panel_back_token,
        view=view,
        sub_policy=sub_policy,
        home_token=view_state.token,
    )
    await tg_edit_message_kb(ctx.chat_id, ctx.message_id, text, reply_markup={"inline_keyboard": keyboard})


async def route_subscription_action(ctx: HotlistCallbackContext, payload: dict[str, Any]) -> bool:
    view_state = _build_view_state(ctx, payload)
    if not view_state.list_key:
        await tg_answer_callback(ctx.cb_id, "参数缺失")
        return True
    if ctx.action.name == "open":
        await tg_answer_callback(ctx.cb_id, "…")
        await _render_hotlist_panel_in_message(
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            chat_type=view_state.chat_type,
            list_key=view_state.list_key,
            list_url=view_state.list_url,
            message_id=ctx.message_id,
            token=view_state.token,
            back_token=view_state.panel_back_token,
            view="main",
        )
        return True
    if ctx.action.name in {"more", "main"}:
        await tg_answer_callback(ctx.cb_id, "…")
        await _render_panel(ctx, view_state, use_network=False, view_override=ctx.action.name)
        return True
    if ctx.action.name in {"sub", "sub_new", "sub_backfill", "sub_include"}:
        await _handle_subscribe_action(ctx, view_state)
        return True
    if ctx.action.name == "unsub":
        delete_subscription(chat_id=view_state.owner_id, list_key=view_state.list_key)
        await tg_answer_callback(ctx.cb_id, "已取消")
        await _render_panel(ctx, view_state, use_network=False)
        return True
    if ctx.action.name in {"mode", "notify", "notify_auto", "policy", "auto"}:
        await tg_answer_callback(
            ctx.cb_id,
            {
                "mode": "已移除：不再提供『模式』切换",
                "notify": "推送已关闭，无需设置",
                "notify_auto": "推送已关闭，无需设置",
                "policy": "已移除策略：订阅默认追新",
                "auto": "已移除：订阅默认建任务",
            }[ctx.action.name],
        )
        await _render_panel(ctx, view_state, use_network=False)
        return True
    if ctx.action.name in {"rules", "rpage", "rset", "rtoggle", "rclr", "radd", "rback", "rclear", "ruleclear"}:
        await _route_rule_action(ctx, view_state)
        return True
    if ctx.action.name == "igclear":
        from douban_hotlist.store import clear_ignores

        clear_ignores(chat_id=view_state.owner_id, list_key=view_state.list_key)
        await tg_answer_callback(ctx.cb_id, "已清空忽略")
        await _render_panel(ctx, view_state, use_network=False)
        return True
    if ctx.action.name == "ignore":
        subject_id = extract_subject_id(ctx.action.arg) or str(ctx.action.arg or "").strip()
        if not subject_id:
            await tg_answer_callback(ctx.cb_id, "未识别到条目")
            return True
        add_ignore(chat_id=view_state.owner_id, list_key=view_state.list_key, subject_id=subject_id)
        await tg_answer_callback(ctx.cb_id, "已忽略")
        await _render_panel(ctx, view_state, use_network=False)
        return True
    if ctx.action.name == "refresh":
        await tg_answer_callback(ctx.cb_id, "刷新中…")
        await _render_panel(ctx, view_state, use_network=True)
        return True
    return False


async def _handle_subscribe_action(ctx: HotlistCallbackContext, view_state: HotlistViewState) -> None:
    was = get_subscription(chat_id=view_state.owner_id, list_key=view_state.list_key)
    if was:
        # 旧面板上的「订阅」按钮再点一次：和网页 /add 一样什么都不改，不重置补抓游标、基线和规则
        await tg_answer_callback(ctx.cb_id, "ℹ️ 已经订阅过，原有补抓进度和规则都保留")
        await _render_panel(ctx, view_state, use_network=False)
        return
    created = create_subscription(
        chat_id=view_state.owner_id,
        list_key=view_state.list_key,
        list_url=view_state.list_url,
        mode=_default_mode(view_state.chat_type),
        system_filters={
            "sub_policy": "new_only",
            "page_size": 20,
            "baseline_pages": 1,
            "backfill_cursor": 0,
            "baseline_ready": False,
            "baseline_attempts": 0,
        },
    )
    if not created:
        await tg_answer_callback(ctx.cb_id, "ℹ️ 已经订阅过，原有补抓进度和规则都保留")
        return
    await tg_answer_callback(ctx.cb_id, "✅ 已订阅")
    await _render_panel(ctx, view_state, use_network=False)
    try:
        from core.task_registry import create_task_logged
        from douban_hotlist.backfill import first_round_with_current, init_baseline_after_subscribe

        if ctx.action.name == "sub_include":
            # 先做基线、再按订阅规则处理当前前 10 名，串在同一个任务里；和网页链接订阅「带上当前」同一条路径
            create_task_logged(
                first_round_with_current(chat_id=view_state.owner_id, list_key=view_state.list_key, count=10),
                name="hotlist_first_round",
            )
        else:
            create_task_logged(init_baseline_after_subscribe(chat_id=view_state.owner_id, list_key=view_state.list_key), name="hotlist_baseline")
    except Exception as exc:
        biz.warn_once("热榜任务调度失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)


def _load_rules(view_state: HotlistViewState) -> dict[str, Any]:
    sub = get_subscription(chat_id=view_state.owner_id, list_key=view_state.list_key)
    if not sub:
        raise SubscriptionNotFoundError("订阅不存在，请刷新")
    view_state.rules_version = int(sub.get("rules_version") or 0)
    view_state.generation = sub.get("generation")
    filters = (sub or {}).get("filters") if isinstance(sub, dict) else {}
    if not isinstance(filters, dict):
        filters = {}
    return dict(filters.get("auto_rules") or {})


async def _render_rules_editor(ctx: HotlistCallbackContext, view_state: HotlistViewState, *, page: str = "main") -> None:
    await tg_answer_callback(ctx.cb_id, "…")
    await _render_rules_panel_in_message(
        chat_id=ctx.chat_id,
        user_id=ctx.user_id,
        chat_type=view_state.chat_type,
        list_key=view_state.list_key,
        list_url=view_state.list_url,
        message_id=ctx.message_id,
        token=view_state.token,
        back_token=view_state.panel_back_token,
        page=page,
    )


async def _persist_rules_update(ctx: HotlistCallbackContext, view_state: HotlistViewState, *, rules: dict[str, Any], notice: str) -> None:
    try:
        patch_subscription_filters(
            chat_id=view_state.owner_id,
            list_key=view_state.list_key,
            patch={"auto_rules": rules},
            expected_version=view_state.rules_version,
            expected_generation=view_state.generation,
        )
    except CONFIG_WRITE_ERRORS as exc:
        await tg_answer_callback(ctx.cb_id, f"规则更新失败：{exc}")
        return
    await tg_answer_callback(ctx.cb_id, notice)
    await _render_rules_editor(ctx, view_state)


def _apply_rset_action(rules: dict[str, Any], raw_arg: str) -> None:
    for pair in [segment for segment in raw_arg.split(";") if segment]:
        if "=" not in pair:
            continue
        key, value = pair.split("=", 1)
        apply_rule_assignment(rules, key, value)


async def _handle_rule_assignment(ctx: HotlistCallbackContext, view_state: HotlistViewState) -> None:
    rules = _load_rules(view_state)
    _apply_rset_action(rules, str(ctx.action.arg or ""))
    await _persist_rules_update(ctx, view_state, rules=rules, notice="已更新")


async def _handle_rule_toggle(ctx: HotlistCallbackContext, view_state: HotlistViewState) -> None:
    rules = _load_rules(view_state)
    if not toggle_rule_flag(rules, ctx.action.arg):
        await tg_answer_callback(ctx.cb_id, "参数错误")
        return
    await _persist_rules_update(ctx, view_state, rules=rules, notice="已更新")


async def _handle_rule_clear_field(ctx: HotlistCallbackContext, view_state: HotlistViewState) -> None:
    rules = _load_rules(view_state)
    if not clear_rule_field(rules, ctx.action.arg):
        await tg_answer_callback(ctx.cb_id, "参数错误")
        return
    await _persist_rules_update(ctx, view_state, rules=rules, notice="已清空")


async def _clear_all_rules(ctx: HotlistCallbackContext, view_state: HotlistViewState, *, render_rules_panel: bool, notice: str) -> None:
    try:
        _load_rules(view_state)
        patch_subscription_filters(
            chat_id=view_state.owner_id,
            list_key=view_state.list_key,
            patch={"auto_rules": {}},
            expected_version=view_state.rules_version,
            expected_generation=view_state.generation,
        )
    except CONFIG_WRITE_ERRORS as exc:
        await tg_answer_callback(ctx.cb_id, f"规则更新失败：{exc}")
        return
    await tg_answer_callback(ctx.cb_id, notice)
    if render_rules_panel:
        await _render_rules_panel_in_message(
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            chat_type=view_state.chat_type,
            list_key=view_state.list_key,
            list_url=view_state.list_url,
            message_id=ctx.message_id,
            token=view_state.token,
            back_token=view_state.panel_back_token,
        )
        return
    await _render_panel(ctx, view_state, use_network=False)


async def _route_rule_action(ctx: HotlistCallbackContext, view_state: HotlistViewState) -> None:
    action = ctx.action.name
    if action == "rules":
        await _render_rules_editor(ctx, view_state)
        return
    if action == "rpage":
        await _render_rules_editor(ctx, view_state, page=str(ctx.action.arg or "main"))
        return
    if action == "rset":
        await _handle_rule_assignment(ctx, view_state)
        return
    if action == "rtoggle":
        await _handle_rule_toggle(ctx, view_state)
        return
    if action == "rclr":
        await _handle_rule_clear_field(ctx, view_state)
        return
    if action == "radd":
        await _store_pending_rule_input(ctx, view_state)
        return
    if action == "rback":
        await tg_answer_callback(ctx.cb_id, "…")
        await _render_hotlist_panel_in_message(
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            chat_type=view_state.chat_type,
            list_key=view_state.list_key,
            list_url=view_state.list_url,
            message_id=ctx.message_id,
            token=view_state.token,
            back_token=view_state.panel_back_token,
        )
        return
    if action == "rclear":
        await _clear_all_rules(ctx, view_state, render_rules_panel=True, notice="已清空")
        return
    await _clear_all_rules(ctx, view_state, render_rules_panel=False, notice="已清空规则")


async def _store_pending_rule_input(ctx: HotlistCallbackContext, view_state: HotlistViewState) -> None:
    field = str(ctx.action.arg or "").strip().lower()
    if field not in {"kw_white", "kw_black", "tag_white", "tag_black", "year_range"}:
        await tg_answer_callback(ctx.cb_id, "参数错误")
        return

    _upsert_pending_rule_input(
        chat_id=ctx.chat_id,
        user_id=ctx.user_id,
        owner_chat_id=view_state.owner_id,
        list_key=view_state.list_key,
        list_url=view_state.list_url,
        chat_type=view_state.chat_type,
        message_id=ctx.message_id,
        panel_token=view_state.token,
        field=field,
        extra="",
    )
    await tg_answer_callback(ctx.cb_id, "…")
    if field == "year_range":
        await tg_send_message(ctx.chat_id, "✍️ 请输入年份范围：\n- 2020-2024\n- ≥2022\n- ≤2018\n- 2023\n- 不限")
        return
    await tg_send_message(ctx.chat_id, "✍️ 请输入内容（多个请用逗号分隔，支持中文逗号/分号），我会把它们追加到规则里。\n发送“清空”可清空该项。")


async def handle_hotlist_callback(cb: Dict[str, Any]) -> None:
    ctx = parse_hotlist_callback(cb)
    if ctx is None:
        return
    if not is_hotlist_enabled():
        await tg_answer_callback(ctx.cb_id, HOTLIST_DISABLED_MESSAGE)
        try:
            await tg_edit_message_kb(ctx.chat_id, ctx.message_id, HOTLIST_DISABLED_MESSAGE, reply_markup={"inline_keyboard": []})
        except Exception:
            biz.detail(
                "ℹ️ [热榜回调]禁用状态旧面板清理失败：已保留 callback toast 提示。可能原因：原消息不可编辑、消息已过期或 Telegram API 临时失败。",
                exc_info=True,
            )
        return
    payload = await load_and_validate_hotlist_payload(ctx)
    if payload is None:
        return
    if await handle_receipt_toggle(ctx, payload):
        return
    if await route_menu_action(ctx, payload):
        return
    try:
        if await route_subscription_action(ctx, payload):
            return
    except CONFIG_WRITE_ERRORS as exc:
        await tg_answer_callback(ctx.cb_id, f"操作失败：{exc}")
        return
    await tg_answer_callback(ctx.cb_id, "未知操作")
