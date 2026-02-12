from __future__ import annotations
from core.task_registry import create_task_logged

"""Douban hotlist feature: callback handlers.

This module is the *router* that wires Telegram callbacks to page renderers and
store operations.
"""

import html
from core.logging import get_biz_logger
from typing import Any, Dict, List, Optional

from douban_hotlist.client import fetch_text
from douban_hotlist.models import HotlistItem
from douban_hotlist.notify import build_preview_message
from douban_hotlist.parser import parse_hotlist_page
from douban_hotlist.store import (
    add_ignore,
    count_ignores,
    delete_subscription,
    get_snapshot,
    get_subscription,
    patch_subscription_filters,
    upsert_subscription,
)
from douban_hotlist.utils import canonical_list_url, extract_subject_id

from tg_bot.callbacks.prefixes import CBPrefix
from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb, tg_send_message
from tg_bot.storage.tables.callback_tokens import get_payload, put_payload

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


def _default_mode(chat_type: str) -> str:
    # 模式已移除：固定为 incremental
    return "incremental"


async def handle_hotlist_callback(cb: Dict[str, Any]) -> None:
    """Callback handler for douban hotlist buttons."""

    try:
        data = str(cb.get("data") or "")
        cb_id = str(cb.get("id") or "")
        msg = cb.get("message") or {}
        chat = msg.get("chat") or {}
        from_user = cb.get("from") or {}
        chat_id = int(chat.get("id") or 0)
        user_id = int(from_user.get("id") or 0)
        message_id = int(msg.get("message_id") or 0)
    except (ValueError, TypeError, KeyError) as e:
        biz.detail(
            "ℹ️ [热榜回调]解析回调参数失败：无法从回调数据中提取必要的参数。"
            "可能原因：回调数据格式不符合预期、数据类型转换失败、或数据被截断。"
            "影响：用户点击热榜按钮后无法执行操作",
            reason=type(e).__name__
        )
        return

    owner_id = _owner_chat_id(chat_id)

    if not data.startswith(str(CBPrefix.HOTLIST)):
        return

    rest = data[len(str(CBPrefix.HOTLIST)) :]
    parts = rest.split(":")
    if len(parts) < 2:
        await tg_answer_callback(cb_id, "参数错误")
        return

    action = str(parts[0] or "").strip().lower()
    token = str(parts[1] or "").strip()
    args = [str(x or "").strip() for x in parts[2:]] if len(parts) >= 3 else []
    view = "main"
    if args and args[-1].startswith("v="):
        try:
            view = str(args[-1].split("=", 1)[1] or "").strip().lower() or "main"
        except (ValueError, IndexError) as e:
            biz.detail(
                "ℹ️ [热榜回调]解析视图参数失败：无法从参数中提取视图名称。"
                "可能原因：参数格式异常、分隔符缺失、或参数值为空。"
                "影响：使用默认视图'main'继续处理",
                args=args[-1] if args else "N/A",
                reason=type(e).__name__
            )
            view = "main"
        args = args[:-1]
    if view not in ("main", "more"):
        view = "main"
    arg = args[0] if args else ""

    payload = get_payload(token)
    if not payload or not isinstance(payload, dict):
        await tg_answer_callback(cb_id, "已过期，请重新发送榜单链接")
        return

    # Basic validation
    if int(payload.get("chat_id") or 0) != chat_id:
        await tg_answer_callback(cb_id, "已过期，请重新发送榜单链接")
        return
    if int(payload.get("user_id") or 0) not in (0, user_id):
        await tg_answer_callback(cb_id, "无权限")
        return

    # --- One-off receipt message (订阅（包含当前）) expand/collapse ---
    if str(payload.get("kind") or "").strip() == "hotlist_sub_receipt" and action in {"exp", "col"}:
        try:
            expanded = True if action == "exp" else False
            txt, rm = _render_hotlist_sub_receipt_text(payload, expanded=expanded, token=token)
            await tg_answer_callback(cb_id, "…")
            await tg_edit_message_kb(chat_id, message_id, txt, reply_markup=(rm or {"inline_keyboard": []}))
        except Exception:
            biz.detail(
                "ℹ️ [热榜回调]热榜收据展开/折叠失败：无法更新订阅收据消息的显示状态。"
                "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                "影响：用户无法展开或折叠订阅详情,但不影响订阅本身",
                exc_info=True
            )
            try:
                await tg_answer_callback(cb_id, "操作失败")
            except (RuntimeError, ValueError) as e:
                biz.detail(
                    "ℹ️ [热榜回调]回调应答失败：无法向 Telegram 发送回调响应。"
                    "可能原因：回调 ID 已过期、网络连接中断、或 Telegram API 暂时不可用。"
                    "影响：用户不会看到操作反馈提示,但不影响实际操作结果",
                    cb_id=cb_id,
                    reason=type(e).__name__
                )
        return

    # ---------------- Menu-style callbacks ----------------
    if action in {"root", "home"}:
        await tg_answer_callback(cb_id, "…")
        await show_hotlist_root(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            message_id=message_id or None,
        )
        return

    if action == "my":
        await tg_answer_callback(cb_id, "…")
        await show_hotlist_menu(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            page=0,
            message_id=message_id or None,
        )
        return

    if action == "hot":
        await tg_answer_callback(cb_id, "…")
        await show_hotlist_builtins_menu(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            page=0,
            message_id=message_id or None,
        )
        return

    if action == "add":
        await tg_answer_callback(cb_id, "…")
        await show_hotlist_add_help(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            message_id=message_id or None,
        )
        return

    if action == "cfg":
        await tg_answer_callback(cb_id, "…")
        await show_hotlist_config_page(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            message_id=message_id or None,
        )
        return

    if action == "rulesmenu":
        await tg_answer_callback(cb_id, "…")
        await show_hotlist_rules_hint(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            message_id=message_id or None,
        )
        return

    if action == "menu":
        await tg_answer_callback(cb_id, "…")
        await show_hotlist_menu(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            page=int(payload.get("page") or 0),
            message_id=message_id or None,
        )
        return

    if action in {"builtins", "builtinsgoto"}:
        await tg_answer_callback(cb_id, "…")
        await show_hotlist_builtins_menu(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            page=int(payload.get("page") or 0),
            message_id=message_id or None,
        )
        return

    if action == "menugoto":
        await tg_answer_callback(cb_id, "…")
        await show_hotlist_menu(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            page=0,
            message_id=message_id or None,
        )
        return

    if action == "bopen":
        # Open builtin preset panel in-place.
        await tg_answer_callback(cb_id, "…")
        key = str(arg or "").strip()
        if not key:
            return
        try:
            from douban_hotlist.builtins import get_builtin_lists

            url = ""
            for it in (get_builtin_lists() or []):
                if str((it or {}).get("key") or "").strip() == key:
                    url = str((it or {}).get("url") or "")
                    break
            if not url:
                await tg_answer_callback(cb_id, "未找到该内置榜单")
                return
            await show_hotlist_preview(
                chat_id=chat_id,
                user_id=user_id,
                chat_type=str(payload.get("chat_type") or ""),
                url=url,
                message_id=message_id or None,
            )
        except Exception:
            biz.detail("打开内置榜单失败", exc_info=True)
        return

    if action in {"how", "howto"}:
        await tg_answer_callback(cb_id, "…")
        await show_hotlist_add_help(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            message_id=message_id or None,
        )
        return

    # Backward compatibility: old "我的榜单" buttons used a *menu token* and
    # passed list_key as an extra arg (open:<menu_tok>:<list_key>). That menu
    # token does not include list_key/list_url, so panel actions would fail.
    # Here we mint a proper panel token on-the-fly so subsequent clicks work.
    if action == "open" and (not str(payload.get("list_key") or "").strip()) and str(arg or "").strip():
        key0 = str(arg or "").strip()
        try:
            sub0 = get_subscription(chat_id=owner_id, list_key=key0) or {}
            url0 = str(sub0.get("list_url") or "").strip() if isinstance(sub0, dict) else ""
        except (RuntimeError, ValueError) as e:
            biz.detail("获取订阅失败", list_key=key0, reason=type(e).__name__)
            url0 = ""
        if not url0:
            url0 = canonical_list_url(key0)
        panel_tok = put_payload(
            {
                "kind": "hotlist_panel",
                "chat_id": int(chat_id),
                "user_id": int(user_id),
                "chat_type": str(payload.get("chat_type") or ""),
                "list_key": key0,
                "list_url": url0,
                "menu_token": token,
            },
            ttl_sec=3600,
        )
        await tg_answer_callback(cb_id, "…")
        await _render_hotlist_panel_in_message(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=str(payload.get("chat_type") or ""),
            list_key=key0,
            list_url=url0,
            message_id=message_id,
            token=panel_tok,
            back_token=token,
            view="main",
        )
        return

    # ---------------- Panel-style callbacks ----------------
    list_key = str(payload.get("list_key") or "")
    list_url = str(payload.get("list_url") or "") or canonical_list_url(list_key)
    chat_type = str(payload.get("chat_type") or "")

    if not list_key:
        await tg_answer_callback(cb_id, "参数缺失")
        return

    # If this panel was opened from /hotlist menu, keep a "back" button.
    panel_back_token: Optional[str] = str(payload.get("menu_token") or "") or None

    if action == "open":
        await tg_answer_callback(cb_id, "…")
        await _render_hotlist_panel_in_message(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            list_key=list_key,
            list_url=list_url,
            message_id=message_id,
            token=token,
            back_token=panel_back_token,
            view="main",
        )
        return

    async def _render_panel(*, use_network: bool, note: str = "", view2: Optional[str] = None) -> None:
        """Render panel.

        - For toggle actions: use_network=False (fast, no web request)
        - For explicit refresh: use_network=True
        """

        v2 = (str(view2 or view or "") or "main").lower()
        if v2 not in ("main", "more"):
            v2 = "main"

        sub2 = get_subscription(chat_id=owner_id, list_key=list_key)
        subscribed2 = bool(sub2)
        notify2, notify_auto2, auto2, top_n2, rules_text2, sub_policy2, page_size2, backfill_cursor2 = _read_flags(
            sub=sub2, chat_type=chat_type
        )
        ignore2 = count_ignores(chat_id=owner_id, list_key=list_key)

        title = list_key
        resolved_url = list_url
        items: List[HotlistItem] = []

        # Default: render from snapshot (no network)
        snap = get_snapshot(list_key) or {}
        title = str(snap.get("list_title") or title)
        items = items_from_snapshot(snap.get("last_items") or [])

        if use_network:
            try:
                html2 = await fetch_text(list_url)
                res = parse_hotlist_page(list_url, html2)
                title = str(res.list_title or title)
                resolved_url = str(res.list_url or resolved_url)
                items = list(res.items or [])
            except Exception:
                biz.detail("热榜网络刷新失败，回退到快照", exc_info=True)
                if not note:
                    reason = str(snap.get("last_error_reason") or "")
                    note = reason or "解析失败，可稍后再试（或检查代理）"

        txt = build_preview_message(
            list_title=title,
            list_url=resolved_url,
            items=list(items or []),
            subscribed=subscribed2,
            notify_new_items=bool(notify2),
            notify_auto_result=bool(notify_auto2),
            auto_create_on=bool(auto2),
            ignore_count=ignore2,
            top_n=top_n2,
            rules_text=rules_text2,
            sub_policy=sub_policy2,
            page_size=page_size2,
            backfill_cursor=backfill_cursor2,
        )
        if note:
            # Panel text may contain HTML anchors; escape the note defensively.
            try:
                txt = f"{txt}\n\n{html.escape(str(note), quote=False)}"
            except (ValueError, TypeError) as e:
                biz.detail("转义提示文本失败", note=note[:50] if note else "N/A", reason=type(e).__name__)
                txt = f"{txt}\n\n{str(note)}"

        preview_sids = [getattr(it, "subject_id", "") for it in (items or []) if getattr(it, "subject_id", "")]
        kb = _build_keyboard(
            token=token,
            subscribed=subscribed2,
            list_url=resolved_url,
            notify_new=bool(notify2),
            notify_auto=bool(notify_auto2),
            auto_create_on=bool(auto2),
            preview_subject_ids=preview_sids,
            page_size=page_size2,
            back_token=panel_back_token,
            view=v2,
            sub_policy=sub_policy2,
            home_token=token,
        )
        await tg_edit_message_kb(chat_id, message_id, txt, reply_markup={"inline_keyboard": kb})

    # View switching
    if action == "more":
        await tg_answer_callback(cb_id, "…")
        await _render_panel(use_network=False, view2="more")
        return
    if action == "main":
        await tg_answer_callback(cb_id, "…")
        await _render_panel(use_network=False, view2="main")
        return

    # Actions
    if action in ("sub", "sub_new", "sub_backfill", "sub_include"):
        # 仅提供“订阅”：默认只追后续新出的。
        # 默认只追后续新出的；如选择“包含当前”，会额外处理一次当前榜单条目。
        was = get_subscription(chat_id=owner_id, list_key=list_key)
        upsert_subscription(chat_id=owner_id, list_key=list_key, list_url=list_url, mode=_default_mode(chat_type))

        # 无论旧按钮传什么 action，都统一落为 new_only（订阅默认追新）
        patch_subscription_filters(
            chat_id=owner_id,
            list_key=list_key,
            patch={
                "sub_policy": "new_only",
                "page_size": 20,
                "baseline_pages": 1,
                "backfill_cursor": 0,
                "baseline_ready": False,
                "baseline_attempts": 0,
            },
        )

        await tg_answer_callback(cb_id, "✅ 已订阅")
        await _render_panel(use_network=False)

        # 初始化基线，避免立刻把历史当新增
        if not was:
            try:
                from douban_hotlist.backfill import init_baseline_after_subscribe
                from core.task_registry import create_task_logged

                create_task_logged(
                    init_baseline_after_subscribe(chat_id=owner_id, list_key=list_key),
                    name="hotlist_baseline",
                )

                # “包含当前”：订阅当下额外处理一次当前榜单条目（不影响后续默认追新）
                if str(action) == "sub_include":
                    try:
                        from douban_hotlist.backfill import include_current_once_after_subscribe
                        from core.task_registry import create_task_logged

                        create_task_logged(
                            include_current_once_after_subscribe(chat_id=owner_id, list_key=list_key, limit=10),
                            name="hotlist_include_current",
                        )
                    except (ImportError, RuntimeError) as e:
                        biz.warning("热榜包含当前任务调度失败", list_key=list_key, reason=type(e).__name__)

            except (ImportError, RuntimeError, ValueError) as e:
                biz.warning("热榜基线初始化任务调度失败", list_key=list_key, reason=type(e).__name__)
        return

    if action == "unsub":
        delete_subscription(chat_id=owner_id, list_key=list_key)
        await tg_answer_callback(cb_id, "已取消")
        await _render_panel(use_network=False)
        return

    if action == "mode":
        # Backward compatibility for old inline buttons
        await tg_answer_callback(cb_id, "已移除：不再提供『模式』切换")
        await _render_panel(use_network=False)
        return

    if action == "notify":
        # Backward compatibility for old inline buttons
        await tg_answer_callback(cb_id, "推送已关闭，无需设置")
        await _render_panel(use_network=False)
        return

    if action == "notify_auto":
        await tg_answer_callback(cb_id, "推送已关闭，无需设置")
        await _render_panel(use_network=False)
        return

    if action == "policy":
        # 兼容旧面板：策略已移除，订阅默认追新
        await tg_answer_callback(cb_id, "已移除策略：订阅默认追新")
        await _render_panel(use_network=False)
        return

    if action == "auto":
        # per-sub 自动建任务开关已移除：订阅默认建任务（仅受全局开关控制）
        await tg_answer_callback(cb_id, "已移除：订阅默认建任务")
        await _render_panel(use_network=False)
        return

    if action == "rules":
        await tg_answer_callback(cb_id, "…")
        await _render_rules_panel_in_message(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            list_key=list_key,
            list_url=list_url,
            message_id=message_id,
            token=token,
            back_token=panel_back_token,
            page="main",
        )
        return

    if action == "rpage":
        await tg_answer_callback(cb_id, "…")
        await _render_rules_panel_in_message(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            list_key=list_key,
            list_url=list_url,
            message_id=message_id,
            token=token,
            back_token=panel_back_token,
            page=str(arg or "main"),
        )
        return

    if action == "rset":
        # arg format: key=value (value may be empty -> remove)
        kv = str(arg or "")
        if "=" not in kv:
            await tg_answer_callback(cb_id, "参数错误")
            return
        k, v = kv.split("=", 1)
        k = str(k or "").strip().lower()
        v = str(v or "").strip()
        try:
            from douban_hotlist.rules import read_auto_rules

            sub2 = get_subscription(chat_id=owner_id, list_key=list_key)
            f = (sub2 or {}).get("filters") if isinstance(sub2, dict) else {}
            if not isinstance(f, dict):
                f = {}
            rules = read_auto_rules(f) or {}

            if v == "":
                # remove key
                rules.pop(k, None)
                # year_min cleared => also clear year_max to avoid half-states from old UI
                if k in ("year_min", "year_max"):
                    rules.pop("year_min", None)
                    rules.pop("year_max", None)
            elif k == "min_rating":
                try:
                    rules[k] = float(v)
                except (ValueError, TypeError) as e:
                    biz.detail("解析评分失败", value=v, reason=type(e).__name__)
                    rules.pop(k, None)
            elif k == "auto_top_n":
                try:
                    n = int(float(v))
                    if n > 0:
                        rules[k] = n
                    else:
                        rules.pop(k, None)
                except (ValueError, TypeError) as e:
                    biz.detail("解析top_n失败", value=v, reason=type(e).__name__)
                    rules.pop(k, None)
            elif k in ("year_min", "year_max"):
                try:
                    y = int(float(v))
                    # when setting a preset year_min, clear year_max by default
                    if k == "year_min":
                        rules["year_min"] = y
                        rules.pop("year_max", None)
                    else:
                        rules["year_max"] = y
                except (ValueError, TypeError) as e:
                    biz.detail("解析年份失败", key=k, value=v, reason=type(e).__name__)
                    rules.pop(k, None)
            else:
                # Unknown key: ignore
                pass

            patch_subscription_filters(chat_id=owner_id, list_key=list_key, patch={"auto_rules": rules})
            await tg_answer_callback(cb_id, "已更新")
        except Exception:
            biz.detail("热榜规则设置失败", exc_info=True)
            await tg_answer_callback(cb_id, "失败")

        await _render_rules_panel_in_message(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            list_key=list_key,
            list_url=list_url,
            message_id=message_id,
            token=token,
            back_token=panel_back_token,
            page="main",
        )
        return

    if action == "rtoggle":
        key = str(arg or "").strip().lower()
        try:
            from douban_hotlist.rules import read_auto_rules

            sub2 = get_subscription(chat_id=owner_id, list_key=list_key)
            f = (sub2 or {}).get("filters") if isinstance(sub2, dict) else {}
            if not isinstance(f, dict):
                f = {}
            rules = read_auto_rules(f) or {}

            if key == "block_unrated":
                rules["block_unrated"] = (not bool(rules.get("block_unrated")))
            elif key == "strict_meta":
                # default True; toggle between True/False explicitly
                cur = rules.get("strict_meta")
                cur_b = True if cur is None else bool(cur)
                rules["strict_meta"] = (not cur_b)
            else:
                await tg_answer_callback(cb_id, "参数错误")
                return

            patch_subscription_filters(chat_id=owner_id, list_key=list_key, patch={"auto_rules": rules})
            await tg_answer_callback(cb_id, "已更新")
        except Exception:
            biz.detail("热榜规则切换失败", exc_info=True)
            await tg_answer_callback(cb_id, "失败")

        # keep simple: return to main rule page
        await _render_rules_panel_in_message(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            list_key=list_key,
            list_url=list_url,
            message_id=message_id,
            token=token,
            back_token=panel_back_token,
            page="main",
        )
        return

    if action == "rclr":
        key = str(arg or "").strip().lower()
        try:
            from douban_hotlist.rules import read_auto_rules

            sub2 = get_subscription(chat_id=owner_id, list_key=list_key)
            f = (sub2 or {}).get("filters") if isinstance(sub2, dict) else {}
            if not isinstance(f, dict):
                f = {}
            rules = read_auto_rules(f) or {}

            if key in ("kw_white", "kw_black", "tag_white", "tag_black"):
                rules.pop(key, None)
            elif key in ("year", "years"):
                rules.pop("year_min", None)
                rules.pop("year_max", None)
            else:
                await tg_answer_callback(cb_id, "参数错误")
                return

            patch_subscription_filters(chat_id=owner_id, list_key=list_key, patch={"auto_rules": rules})
            await tg_answer_callback(cb_id, "已清空")
        except Exception:
            biz.detail("热榜规则清空失败", exc_info=True)
            await tg_answer_callback(cb_id, "失败")

        await _render_rules_panel_in_message(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            list_key=list_key,
            list_url=list_url,
            message_id=message_id,
            token=token,
            back_token=panel_back_token,
            page="main",
        )
        return

    if action == "radd":
        field = str(arg or "").strip().lower()
        if field not in {"kw_white", "kw_black", "tag_white", "tag_black", "year_range"}:
            await tg_answer_callback(cb_id, "参数错误")
            return
        try:
            from tg_bot.storage import upsert_pending_rule_input

            upsert_pending_rule_input(
                chat_id=chat_id,
                user_id=user_id,
                owner_chat_id=owner_id,
                list_key=list_key,
                list_url=list_url,
                chat_type=chat_type,
                message_id=message_id,
                panel_token=token,
                field=field,
                extra="",
            )
        except Exception:
            biz.detail("待输入规则保存失败", exc_info=True)

        await tg_answer_callback(cb_id, "…")
        if field == "year_range":
            await tg_send_message(chat_id, "✍️ 请输入年份范围：\n- 2020-2024\n- ≥2022\n- ≤2018\n- 2023\n- 不限")
        else:
            await tg_send_message(chat_id, "✍️ 请输入内容（多个用逗号/空格/| 分隔），我会把它们追加到规则里。\n发送“清空”可清空该项。")
        return

    if action == "rback":
        await tg_answer_callback(cb_id, "…")
        await _render_hotlist_panel_in_message(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            list_key=list_key,
            list_url=list_url,
            message_id=message_id,
            token=token,
            back_token=panel_back_token,
        )
        return

    if action == "rclear":
        patch_subscription_filters(chat_id=owner_id, list_key=list_key, patch={"auto_rules": {}})
        await tg_answer_callback(cb_id, "已清空")
        await _render_rules_panel_in_message(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            list_key=list_key,
            list_url=list_url,
            message_id=message_id,
            token=token,
            back_token=panel_back_token,
        )
        return

    if action == "ruleclear":
        # Clear auto-rules without entering the rule editor.
        try:
            patch_subscription_filters(chat_id=owner_id, list_key=list_key, patch={"auto_rules": {}})
            await tg_answer_callback(cb_id, "已清空规则")
        except (RuntimeError, ValueError) as e:
            biz.detail("清空规则失败", list_key=list_key, reason=type(e).__name__)
            await tg_answer_callback(cb_id, "失败")
        await _render_panel(use_network=False)
        return

    if action == "igclear":
        # Clear ignore list.
        try:
            from douban_hotlist.store import clear_ignores

            clear_ignores(chat_id=owner_id, list_key=list_key)
            await tg_answer_callback(cb_id, "已清空忽略")
        except (RuntimeError, ValueError) as e:
            biz.detail("清空忽略列表失败", list_key=list_key, reason=type(e).__name__)
            await tg_answer_callback(cb_id, "失败")
        await _render_panel(use_network=False)
        return

    if action == "ignore":
        sid = extract_subject_id(arg) or str(arg or "").strip()
        if not sid:
            await tg_answer_callback(cb_id, "未识别到条目")
            return
        add_ignore(chat_id=owner_id, list_key=list_key, subject_id=sid)
        await tg_answer_callback(cb_id, "已忽略")
        await _render_panel(use_network=False)
        return

    if action == "refresh":
        await tg_answer_callback(cb_id, "刷新中…")
        await _render_panel(use_network=True)
        return

    await tg_answer_callback(cb_id, "未知操作")


__all__ = ["handle_hotlist_callback"]