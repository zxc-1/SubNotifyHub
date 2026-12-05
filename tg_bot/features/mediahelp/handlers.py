from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from importlib import import_module
from types import ModuleType
from typing import Any, Dict, List, Optional
from uuid import uuid4

from application.usecases.subscription_entrypoints import get_native_subscription_backend, library_actor, native_selected
from core.logging import get_biz_logger
from domain.media_workflows.errors import MediaWorkflowError
from forward_bridge.http_client import have_token, mh_execute_subscription, mh_request_text
from forward_bridge.sub_cache import get_subscriptions_snapshot
from forward_bridge.subscription_api import ensure_native_from_payload
from forward_bridge.subscription_identity import entry_media_type, lookup_entry
from forward_bridge.subscriptions import (
    SUB_CACHE,
    build_subscribe_payload,
    create_mediahelp_sub_task,  # type: ignore
    refresh_sub_cache,
)
from integrations.tmdb_match import fetch_tmdb_detail, search_candidates_via_tmdb
from integrations.tmdb_match.search_result import TmdbSearchError
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb, tg_send_message
from settings.timeouts import TimeoutCategory, get_timeout
from tg_bot.common.outmsg import user_error_text

from ...common.pick_ui import build_pick_keyboard, format_candidate_line
from ...storage import create_pending_choice, init_db, toggle_lixian_dir_pick_mode

biz = get_biz_logger(__name__)


def build_mediahelp_workflow_trace() -> dict[str, object]:
    return {
        "route": "mediahelp_menu",
        "steps": ["menu", "detail"],
        "detail_actions": ["change_default_dir", "execute"],
    }


def _menu_module() -> ModuleType:
    return import_module("tg_bot.common.menu")


def _mediahelp_ui_module() -> ModuleType:
    return import_module("tg_bot.features.mediahelp.ui")


def _hotlist_ui_pages_module() -> ModuleType:
    return import_module("tg_bot.features.hotlist.ui_pages")


def _crawler_handlers_module() -> ModuleType:
    return import_module("tg_bot.features.crawler.handlers")


def _menu_cb_prefix() -> str:
    return str(_menu_module()._MENU_CB_PREFIX)


async def _send_help_view(*args, **kwargs):
    return await _menu_module()._send_help_view(*args, **kwargs)


async def _send_link_menu(*args, **kwargs):
    return await _menu_module()._send_link_menu(*args, **kwargs)


async def _send_lixian_menu(*args, **kwargs):
    return await _menu_module()._send_lixian_menu(*args, **kwargs)


async def _send_main_menu(*args, **kwargs):
    return await _menu_module()._send_main_menu(*args, **kwargs)


def _fmt_season_brief(*args, **kwargs):
    return _mediahelp_ui_module()._fmt_season_brief(*args, **kwargs)


def _account_handlers_module() -> ModuleType:
    return import_module("tg_bot.features.account.handlers")


def _account_views_module() -> ModuleType:
    return import_module("tg_bot.features.account.views")


def _cloud115_commands_module() -> ModuleType:
    return import_module("tg_bot.features.cloud115.commands")


def _cloud115_dir_browser_module() -> ModuleType:
    return import_module("tg_bot.features.cloud115.dir_browser")


def _cloud115_qr_login_module() -> ModuleType:
    return import_module("tg_bot.features.cloud115.qr_login")


def _cloud115_persistence_module() -> ModuleType:
    return import_module("tg_bot.features.cloud115.persistence")


def _share_views_module() -> ModuleType:
    return import_module("tg_bot.features.share.views")


def _rapid_handlers_module() -> ModuleType:
    return import_module("tg_bot.features.rapid.handlers")


async def send_account_panel(*args, **kwargs):
    return await _account_handlers_module().send_account_panel(*args, **kwargs)


def mediahelp_need_config_or_relogin_msg(*args, **kwargs):
    return _account_views_module().mediahelp_need_config_or_relogin_msg(*args, **kwargs)


async def _handle_cmd_queue(*args, **kwargs):
    return await _cloud115_commands_module()._handle_cmd_queue(*args, **kwargs)


async def _start_dir_browser(*args, **kwargs):
    return await _cloud115_dir_browser_module()._start_dir_browser(*args, **kwargs)


async def handle_cloud115_qrcode_login(*args, **kwargs):
    return await _cloud115_qr_login_module().handle_cloud115_qrcode_login(*args, **kwargs)


async def persist_cloud115_dir_async(*args, **kwargs):
    return await _cloud115_persistence_module().persist_cloud115_dir_async(*args, **kwargs)


async def render_link_help_view(*args, **kwargs):
    return await _share_views_module().render_link_help_view(*args, **kwargs)


async def update_subscription_and_add_link(uuid: str, link: str) -> bool:
    """Update subscription with a link then run it."""
    if not uuid or not link:
        return False
    if native_selected():
        try:
            backend = get_native_subscription_backend()
            actor = library_actor("tg", "subscription-source")
            item = await backend.get(actor, uuid)
            await backend.add_source(actor, uuid, item["revision"], link, None, uuid4().hex)
            return True
        except MediaWorkflowError:
            return False
    method = "POST"
    path = f"/api/v1/subscription/update/{uuid}"
    link_snip = (link[:120] + "…") if len(link) > 120 else link

    try:
        data = {"links": [link]}
        status_code, _txt, snip = await mh_request_text(
            method,
            path,
            json=data,
            timeout=get_timeout(TimeoutCategory.MH_API),
            text_snip_len=600,
        )
        if status_code not in (200, 204):
            biz.warn(
                f"⚠️ 更新 MediaHelp 订阅失败：HTTP 状态码={status_code}，响应={snip}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "可能原因：订阅 UUID 无效、MediaHelp 服务异常或网络问题。"
                "影响：订阅可能未生效，链接未添加到订阅中",
                stage="mh_update_subscription",
                method=method,
                path=path,
                status_code=status_code,
                sub_uuid=uuid,
                link_snip=link_snip,
                resp_snip=snip,
            )
            return False
    except Exception:
        biz.fail(
            "❌ 更新订阅时发生错误：调用 MediaHelp API 更新订阅时发生异常。可能原因：网络问题、MediaHelp 服务不可用或请求超时。影响：订阅未更新，链接未添加。",
            stage="mh_update_subscription_exception",
            method=method,
            path=path,
            sub_uuid=uuid,
            link_snip=link_snip,
            timeout_s=get_timeout(TimeoutCategory.MH_API),
            exc_info=True,
        )
        return False

    try:
        await mh_execute_subscription(uuid)
    except Exception:
        biz.fail(
            "❌ 执行订阅时发生错误：调用 MediaHelp API 执行订阅时发生异常。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "可能原因：网络问题、MediaHelp 服务不可用或订阅配置异常。"
            "影响：订阅已更新但未立即执行，将在下次定时任务时执行",
            stage="mh_execute_subscription_exception",
            sub_uuid=uuid,
            timeout_s=get_timeout(TimeoutCategory.MH_API),
            exc_info=True,
        )
    return True


async def _ensure_sub_title(ent: Dict[str, Any]) -> None:
    """Fill missing subscription name in cache via TMDB."""
    if not isinstance(ent, dict):
        return
    if str(ent.get("name") or "").strip():
        return
    try:
        tid = int(ent.get("tmdb_id") or 0)
    except Exception:
        biz.detail("ℹ️ 解析 tmdb_id 失败：无法从订阅条目中提取 TMDB ID。可能原因：条目数据格式异常。影响：无法获取 TMDB 详情来填充标题")
        tid = 0
    if tid <= 0:
        return
    prefer = str(ent.get("media_type") or "").strip().lower() or None
    try:
        detail = await fetch_tmdb_detail(tid, prefer_media_type=prefer)
    except Exception:
        biz.detail(
            "ℹ️ 获取 TMDB 详情失败：无法从 TMDB 获取订阅的标题信息。"
            "可能原因：TMDB API 不可用、网络问题或 TMDB ID 无效。"
            "影响：订阅标题将保持为空或使用 TMDB ID 显示"
        )
        detail = None
    if detail:
        ent["name"] = str(detail.get("title") or ent.get("name") or "").strip()
        if ent.get("year") in (None, "", 0):
            ent["year"] = detail.get("year")


@dataclass(frozen=True)
class _MenuCallbackContext:
    data: str
    cbid: str
    chat_id: int
    user_id: int
    chat_type: str
    message_id: int
    kind: str
    act: str
    arg: str


def _menu_callback_context(cb: Dict[str, Any]) -> _MenuCallbackContext:
    data = str(cb.get("data") or "").strip()
    msg = cb.get("message") or {}
    chat = (msg or {}).get("chat") or {}
    frm = cb.get("from") or {}
    rest = data[len(_menu_cb_prefix()) :]
    parts = rest.split(":", 2)
    return _MenuCallbackContext(
        data=data,
        cbid=str(cb.get("id") or "").strip(),
        chat_id=int((chat or {}).get("id") or 0),
        user_id=int((frm or {}).get("id") or 0),
        chat_type=str((chat or {}).get("type") or ""),
        message_id=int((msg or {}).get("message_id") or 0),
        kind=(parts[0] or "").strip(),
        act=(parts[1] or "").strip() if len(parts) > 1 else "",
        arg=(parts[2] or "").strip() if len(parts) > 2 else "",
    )


def _int_arg(value: str, default: int, *, detail: str) -> int:
    try:
        return int(value or default)
    except Exception:
        biz.detail(detail)
        return default


async def _handle_menu_go(ctx: _MenuCallbackContext) -> None:
    await tg_answer_callback(ctx.cbid, "")
    if ctx.act in ("main", "start"):
        await _send_main_menu(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id)
    elif ctx.act == "lixian":
        await _send_lixian_menu(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id)
    elif ctx.act == "link":
        await _send_link_menu(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id)
    elif ctx.act == "crawler":
        await _crawler_handlers_module().handle_cmd_crawler(
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            chat_type=ctx.chat_type,
            text="",
            edit_message_id=ctx.message_id,
        )
    elif ctx.act == "rapid":
        await _rapid_handlers_module().send_rapid_menu(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id)
    elif ctx.act == "hotlist":
        await _hotlist_ui_pages_module().show_hotlist_root(
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            chat_type=str(ctx.chat_type or ""),
            message_id=ctx.message_id,
        )
    elif ctx.act == "account":
        await send_account_panel(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id)
    elif ctx.act == "help":
        await _send_help_view(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id)
    else:
        await tg_answer_callback(ctx.cbid, "未知页面")


async def _handle_menu_sub_detail(ctx: _MenuCallbackContext) -> None:
    media_type, token_id = _parse_identity_token(ctx.act)
    tid = _int_arg(str(token_id), 0, detail="ℹ️ 解析 tid 失败：无法将回调参数转换为 TMDB ID。可能原因：参数格式不正确。影响：将使用默认值 0")
    back_page = _int_arg(ctx.arg, 1, detail="ℹ️ 解析 back_page 失败：无法将回调参数转换为页码。可能原因：参数格式不正确。影响：将使用默认页码 1")
    await send_sub_detail(ctx.chat_id, ctx.user_id, tid, media_type=media_type, back_page=back_page, edit_message_id=ctx.message_id)


async def _handle_menu_run(ctx: _MenuCallbackContext) -> None:
    await tg_answer_callback(ctx.cbid, "执行中…")
    await handle_cmd_run(ctx.chat_id, [ctx.act], user_id=ctx.user_id, edit_message_id=ctx.message_id)


async def _handle_dirreset_action(ctx: _MenuCallbackContext) -> None:
    try:
        ok = await persist_cloud115_dir_async("0", "115 默认目录")
    except Exception:
        biz.detail("ℹ️ 重置目录失败：无法将 115 目录设置重置为默认值。可能原因：配置文件权限不足或磁盘 I/O 错误。影响：目录设置未更改")
        ok = False
    await tg_send_message(ctx.chat_id, "✅ 已恢复为 115 默认目录" if ok else "❌ 保存失败：请检查 /data/.env 权限")


async def _handle_dirpick_action(ctx: _MenuCallbackContext) -> None:
    mode = await asyncio.to_thread(toggle_lixian_dir_pick_mode, ctx.user_id)
    # 状态提示走 toast，避免在原地刷新菜单之外再新发一条独立聊天消息。
    tip = "🧭 已开启：提交前弹出目录选择" if mode == "ask" else "🧭 已关闭：使用默认目录直接提交"
    await tg_answer_callback(ctx.cbid, tip)
    await _send_lixian_menu(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id)


async def _handle_paged_sub_action(ctx: _MenuCallbackContext) -> None:
    page = _int_arg(ctx.arg, 1, detail="ℹ️ 解析页码失败：无法将回调参数转换为订阅列表页码。可能原因：参数格式不正确。影响：将使用默认页码 1")
    await send_sub_menu(ctx.chat_id, ctx.user_id, page=page, edit_message_id=ctx.message_id)


async def _handle_paged_run_action(ctx: _MenuCallbackContext) -> None:
    page = _int_arg(ctx.arg, 1, detail="ℹ️ 解析页码失败：无法将回调参数转换为执行菜单页码。可能原因：参数格式不正确。影响：将使用默认页码 1")
    await send_run_menu(ctx.chat_id, ctx.user_id, page=page, edit_message_id=ctx.message_id)


async def _handle_menu_action(ctx: _MenuCallbackContext) -> None:
    await tg_answer_callback(ctx.cbid, "")
    if ctx.act == "chatid":
        await tg_send_message(ctx.chat_id, f"Chat ID: {ctx.chat_id}\nUser ID: {ctx.user_id}\nChatType: {ctx.chat_type}")
    elif ctx.act == "115login":
        await _handle_115login_action(ctx)
    elif ctx.act == "dir":
        await _start_dir_browser(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id)
    elif ctx.act == "dirreset":
        await _handle_dirreset_action(ctx)
    elif ctx.act == "dirpick":
        await _handle_dirpick_action(ctx)
    elif ctx.act == "queue":
        await _handle_cmd_queue(ctx.chat_id)
    elif ctx.act == "sub":
        await _handle_paged_sub_action(ctx)
    elif ctx.act == "runmenu":
        await _handle_paged_run_action(ctx)
    elif ctx.act in {"bind_help", "map_help", "unbind_help"}:
        await render_link_help_view(ctx.chat_id, ctx.user_id, ctx.message_id, ctx.act)
    else:
        await tg_send_message(ctx.chat_id, "未识别按钮操作")


async def _handle_115login_action(ctx: _MenuCallbackContext) -> None:
    if ctx.chat_type and ctx.chat_type != "private":
        await tg_send_message(ctx.chat_id, "⚠️ 为保护 Cookie，请在私聊中使用 115 扫码登录。")
        return
    await handle_cloud115_qrcode_login(ctx.chat_id, ctx.user_id)


async def process_menu_callback(cb: Dict[str, Any]) -> None:
    """Handle callbacks from tg_bot.common.menu (prefix tgm:)."""
    try:
        ctx = _menu_callback_context(cb)
    except Exception:
        biz.detail("ℹ️ 解析菜单回调参数失败：无法从回调数据中提取操作参数。可能原因：回调数据格式不正确。影响：将返回参数错误提示")
        await tg_answer_callback(str(cb.get("id") or "").strip(), "参数错误")
        return

    if ctx.kind == "go":
        await _handle_menu_go(ctx)
    elif ctx.kind == "noop":
        await tg_answer_callback(ctx.cbid, "")
    elif ctx.kind == "sub":
        await _handle_menu_sub_detail(ctx)
    elif ctx.kind == "subdir":
        from .native_directory import handle_directory_callback

        await handle_directory_callback(ctx)
    elif ctx.kind == "run":
        await _handle_menu_run(ctx)
    elif ctx.kind == "act":
        await _handle_menu_action(ctx)
    else:
        await tg_answer_callback(ctx.cbid, "未知操作")


async def handle_cmd_sub(chat_id: int, user_id: int = 0) -> None:
    """Show subscription list (interactive)."""
    await send_sub_menu(chat_id, user_id, page=1, edit_message_id=None)


# -----------------------------
# MediaHelp subscription menus
# -----------------------------

_SUB_PAGE_SIZE = 8

# Inline keyboard layout: show only titles and arrange horizontally.
# 2 columns is the safest on mobile (iOS/Android) while keeping text readable.
_SUB_MENU_COLS = 2


def _short_btn(text: str, *, max_len: int = 18) -> str:
    """Shorten button text for multi-column inline keyboards."""
    s = (text or "").strip()
    if not s:
        return "(未命名)"
    if len(s) <= max_len:
        return s
    return s[: max(1, max_len - 1)] + "…"


def _kb_pack(btns: List[Dict[str, str]], cols: int) -> List[List[Dict[str, str]]]:
    """Pack buttons into rows with up to `cols` columns."""
    rows: List[List[Dict[str, str]]] = []
    cur: List[Dict[str, str]] = []
    for b in btns:
        cur.append(b)
        if len(cur) >= max(1, int(cols or 1)):
            rows.append(cur)
            cur = []
    if cur:
        rows.append(cur)
    return rows


def _sub_title(ent: Dict[str, Any], tmdb_id: int) -> str:
    name = str((ent or {}).get("name") or (ent or {}).get("title") or "").strip()
    if not name:
        name = f"TMDB {tmdb_id}"
    return name


def _sub_meta(ent: Dict[str, Any]) -> str:
    year = str((ent or {}).get("year") or "").strip()
    media_type = str((ent or {}).get("media_type") or (ent or {}).get("type") or "").strip().lower()
    if media_type == "tv":
        mt = "剧"
    elif media_type == "movie":
        mt = "电影"
    elif media_type:
        mt = media_type
    else:
        mt = ""
    parts = []
    if year:
        parts.append(year)
    if mt:
        parts.append(mt)
    season = _fmt_season_brief(ent)
    if season:
        parts.append(season.replace("（", "").replace("）", ""))
    return " · ".join([p for p in parts if p])


def _clamp_page(page: int, total: int, page_size: int) -> tuple[int, int]:
    pages = max(1, (total + page_size - 1) // page_size)
    if page < 1:
        page = 1
    if page > pages:
        page = pages
    return page, pages


async def send_sub_menu(
    chat_id: int,
    user_id: int,
    *,
    page: int = 1,
    edit_message_id: Optional[int] = None,
) -> None:
    """Render subscription list menu."""
    if not native_selected() and not have_token():
        await tg_send_message(chat_id, mediahelp_need_config_or_relogin_msg())
        return

    try:
        await refresh_sub_cache(force=False)
    except MediaWorkflowError as exc:
        await tg_send_message(chat_id, f"⚠️ 原生订阅暂不可用：{exc.code}")
        return
    except Exception:
        biz.detail(
            "ℹ️ 刷新订阅缓存失败：无法从 MediaHelp 获取最新订阅列表。可能原因：MediaHelp API 不可用或网络问题。影响：将使用可能过期的缓存数据显示订阅列表"
        )

    items = _subscription_menu_items()
    # sort by name then tmdb_id (stable)
    items.sort(key=lambda kv: (_sub_title(kv[1], int(kv[0])).lower(), int(kv[0])))

    total = len(items)
    page, pages = _clamp_page(int(page or 1), total, _SUB_PAGE_SIZE)
    prefix = _menu_cb_prefix()

    start = (page - 1) * _SUB_PAGE_SIZE
    chunk = items[start : start + _SUB_PAGE_SIZE]

    # Keep message body minimal; the inline keyboard is the primary UI.
    lines: List[str] = [f"📋 订阅列表（第 {page}/{pages} 页，共 {total} 条）", "请选择："]
    if not chunk:
        lines.append("（空）")

    # Buttons: title-only, packed horizontally.
    btns: List[Dict[str, str]] = []
    for tid, ent in chunk:
        tid_i = int(tid)
        # SUB_CACHE values are keyed by tmdb_id but may not redundantly store it.
        # _ensure_sub_title expects tmdb_id to be present in the entry.
        if isinstance(ent, dict) and not ent.get("tmdb_id"):
            ent["tmdb_id"] = tid_i
        # Try to fill missing names via TMDB so the menu can show a real title.
        try:
            await _ensure_sub_title(ent)
        except Exception:
            biz.detail("ℹ️ 确保订阅标题失败：无法为订阅条目填充 TMDB 标题。可能原因：TMDB API 不可用或网络问题。影响：该订阅将显示为 TMDB ID 而非标题")
            pass
        title = _sub_title(ent, tid_i)
        btns.append({"text": _short_btn(title, max_len=18), "callback_data": _checked_callback(f"{prefix}sub:{_identity_token(ent, tid_i)}:{page}")})

    kb_rows: List[List[Dict[str, str]]] = _kb_pack(btns, _SUB_MENU_COLS)

    nav_row: List[Dict[str, str]] = []
    if page > 1:
        nav_row.append({"text": "⬅️ 上一页", "callback_data": f"{prefix}act:sub:{page - 1}"})
    if page < pages:
        nav_row.append({"text": "➡️ 下一页", "callback_data": f"{prefix}act:sub:{page + 1}"})
    if nav_row:
        kb_rows.append(nav_row)

    kb_rows.append([{"text": "⬅️ 返回", "callback_data": f"{prefix}go:link"}])
    kb = {"inline_keyboard": kb_rows}

    text = "\n".join(lines)
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)


async def send_sub_detail(
    chat_id: int,
    user_id: int,
    tmdb_id: int,
    *,
    back_page: int = 1,
    media_type: str = "",
    edit_message_id: Optional[int] = None,
) -> None:
    """Show subscription detail view."""
    if not native_selected() and not have_token():
        await tg_send_message(chat_id, mediahelp_need_config_or_relogin_msg())
        return

    try:
        await refresh_sub_cache(force=False)
    except MediaWorkflowError as exc:
        await tg_send_message(chat_id, f"⚠️ 原生订阅暂不可用：{exc.code}")
        return
    except Exception:
        biz.detail(
            "ℹ️ 刷新订阅缓存失败：无法从 MediaHelp 获取最新订阅列表。可能原因：MediaHelp API 不可用或网络问题。影响：将使用可能过期的缓存数据显示订阅详情"
        )

    tid = int(tmdb_id or 0)
    ent = lookup_entry(get_subscriptions_snapshot() if native_selected() else SUB_CACHE, tid, media_type) or {}
    if not ent:
        await tg_send_message(chat_id, "❌ 订阅身份不明确，请从列表重新选择。")
        return
    uuid = str(ent.get("uuid") or "").strip()
    title = _sub_title(ent, tid)
    meta = _sub_meta(ent)
    prefix = _menu_cb_prefix()

    lines = ["🧾 订阅详情", f"🎬 {title}"]
    if meta:
        lines.append(f"ℹ️ {meta}")
    lines.append(f"🆔 TMDB：{tid}")
    if uuid:
        lines.append(f"🔑 UUID：{uuid}")
    else:
        lines.append("⚠️ UUID 缺失（可能需要刷新订阅缓存）")

    directory_callback = f"{prefix}act:dir"
    if native_selected():
        directory_callback = _checked_callback(f"{prefix}subdir:start:{_identity_token(ent, tid)}:{int(back_page or 1)}")
    kb = {
        "inline_keyboard": [
            [
                {"text": "📁 修改默认目录", "callback_data": directory_callback},
                {"text": "▶️ 执行订阅", "callback_data": _checked_callback(f"{prefix}run:{_identity_token(ent, tid)}")},
            ],
            [
                {"text": "⬅️ 返回列表", "callback_data": f"{prefix}act:sub:{int(back_page or 1)}"},
            ],
            [{"text": "⬅️ 返回", "callback_data": f"{prefix}go:link"}],
        ]
    }

    text = "\n".join(lines)
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)


async def send_run_menu(
    chat_id: int,
    user_id: int,
    *,
    page: int = 1,
    edit_message_id: Optional[int] = None,
) -> None:
    """Render 'execute subscription' menu."""
    if not native_selected() and not have_token():
        await tg_send_message(chat_id, mediahelp_need_config_or_relogin_msg())
        return

    try:
        await refresh_sub_cache(force=False)
    except MediaWorkflowError as exc:
        await tg_send_message(chat_id, f"⚠️ 原生订阅暂不可用：{exc.code}")
        return
    except Exception:
        biz.detail(
            "ℹ️ 刷新订阅缓存失败：无法从 MediaHelp 获取最新订阅列表。可能原因：MediaHelp API 不可用或网络问题。影响：将使用可能过期的缓存数据显示执行菜单"
        )

    items = _subscription_menu_items()
    items.sort(key=lambda kv: (_sub_title(kv[1], int(kv[0])).lower(), int(kv[0])))

    total = len(items)
    page, pages = _clamp_page(int(page or 1), total, _SUB_PAGE_SIZE)
    prefix = _menu_cb_prefix()

    start = (page - 1) * _SUB_PAGE_SIZE
    chunk = items[start : start + _SUB_PAGE_SIZE]

    # Keep message body minimal; the inline keyboard is the primary UI.
    lines: List[str] = [f"▶️ 执行订阅（第 {page}/{pages} 页，共 {total} 条）", "请选择："]
    if not chunk:
        lines.append("（空）")

    # Buttons: title-only, packed horizontally.
    btns: List[Dict[str, str]] = []
    for tid, ent in chunk:
        tid_i = int(tid)
        if isinstance(ent, dict) and not ent.get("tmdb_id"):
            ent["tmdb_id"] = tid_i
        # Try to fill missing names via TMDB so the menu can show a real title.
        try:
            await _ensure_sub_title(ent)
        except Exception:
            biz.detail("ℹ️ 确保订阅标题失败：无法为订阅条目填充 TMDB 标题。可能原因：TMDB API 不可用或网络问题。影响：该订阅将显示为 TMDB ID 而非标题")
            pass
        title = _sub_title(ent, tid_i)
        btns.append({"text": _short_btn(title, max_len=18), "callback_data": _checked_callback(f"{prefix}run:{_identity_token(ent, tid_i)}")})

    kb_rows: List[List[Dict[str, str]]] = _kb_pack(btns, _SUB_MENU_COLS)

    nav_row: List[Dict[str, str]] = []
    if page > 1:
        nav_row.append({"text": "⬅️ 上一页", "callback_data": f"{prefix}act:runmenu:{page - 1}"})
    if page < pages:
        nav_row.append({"text": "➡️ 下一页", "callback_data": f"{prefix}act:runmenu:{page + 1}"})
    if nav_row:
        kb_rows.append(nav_row)

    kb_rows.append([{"text": "⬅️ 返回", "callback_data": f"{prefix}go:link"}])
    kb = {"inline_keyboard": kb_rows}

    text = "\n".join(lines)
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)


# Backward-compatible aliases (older callbacks referenced these names)
async def _send_sub_menu(chat_id: int, user_id: int, *, page: int = 1, edit_message_id: Optional[int] = None) -> None:
    await send_sub_menu(chat_id, user_id, page=page, edit_message_id=edit_message_id)


async def _send_run_menu(chat_id: int, user_id: int, *, page: int = 1, edit_message_id: Optional[int] = None) -> None:
    await send_run_menu(chat_id, user_id, page=page, edit_message_id=edit_message_id)


async def handle_cmd_run(chat_id: int, args: List[str], *, user_id: Optional[int] = None, edit_message_id: Optional[int] = None) -> None:
    # edit_message_id 存在时（按钮路径）原地编辑同一条消息，避免"正在执行"+"已触发"发成两条独立聊天消息。
    # 命令路径（/run）无原消息可编辑，edit_message_id=None 时保持发送新消息。
    async def _reply(text: str, *, final: bool = False) -> None:
        if not edit_message_id:
            await tg_send_message(chat_id, text)
            return
        mid = int(edit_message_id)

        async def _edit() -> Any:
            return await tg_edit_message_kb(chat_id, mid, text, reply_markup=None)

        if not final:
            await _edit()
            return
        # 「▶️ 正在执行」之后的结果是最终回执：编辑说不准时改发，免得消息停在「正在执行」、用户再点一次又执行一遍
        await import_module("tg_bot.common.receipt").deliver_receipt(chat_id=chat_id, message_id=mid, text=text, edit=_edit, scope="mediahelp.run")

    if not args:
        await _reply("用法：/run <tmdb_id>")
        return
    actor_id = str(user_id or chat_id)
    if native_selected() and args[0] == "sub:all":
        await _run_all_native(_reply, actor_id)
        return
    target = await _run_target(args[0], _reply)
    if target is None:
        return
    tid, ent, uuid = target
    await _reply(f"▶️ 正在执行：{tid} …")
    await _trigger_run(_reply, actor_id, tid, ent, uuid)


async def _run_all_native(reply: Callable[..., Awaitable[None]], actor_id: str) -> None:
    try:
        receipt = await get_native_subscription_backend().batch_run(library_actor("tg", actor_id), uuid4().hex)
    except MediaWorkflowError as exc:
        await reply(f"⚠️ 原生订阅执行未受理：{exc.code}", final=True)
    else:
        await reply(f"✅ 批量执行已受理（作业 {receipt['job_id']}）", final=True)


async def _run_target(token: str, reply: Callable[..., Awaitable[None]]) -> Optional[tuple[int, dict, str]]:
    """把 /run 的参数解析成缓存里唯一的一条订阅；解析不了时回复原因并返回 None。"""
    try:
        media_type, tid = _parse_identity_token(token)
    except Exception:
        biz.detail("ℹ️ 解析 tmdb_id 失败：无法从命令参数中提取 TMDB ID。可能原因：参数格式不正确或不包含数字。影响：将返回参数错误提示")
        media_type, tid = None, 0
    if tid <= 0:
        await reply("❌ 参数错误：tmdb_id")
        return None
    if not native_selected() and not have_token():
        await reply(mediahelp_need_config_or_relogin_msg())
        return None
    try:
        await refresh_sub_cache(force=False)
    except MediaWorkflowError as exc:
        await reply(f"⚠️ 原生订阅暂不可用：{exc.code}")
        return None
    ent = lookup_entry(get_subscriptions_snapshot() if native_selected() else SUB_CACHE, tid, media_type)
    uuid = str((ent or {}).get("uuid") or "").strip()
    if not uuid:
        await reply(f"❌ 找不到明确订阅：{tid}，请从列表重新选择。")
        return None
    return tid, ent, uuid


async def _trigger_run(reply: Callable[..., Awaitable[None]], actor_id: str, tid: int, ent: dict, uuid: str) -> None:
    if native_selected():
        await _trigger_native_run(reply, actor_id, ent, uuid)
        return
    try:
        ok, detail = await mh_execute_subscription(uuid)
    except Exception as e:
        biz.warn("⚠️ 媒体订阅执行失败：触发订阅执行时发生异常。建议检查订阅状态与后端服务连通性。", 错误=str(e), exc_info=True)
        await reply(user_error_text("执行", e), final=True)
        return
    # MediaHelp 回 5xx、404 这类失败时不抛异常，只返回 (False, 响应片段)：执行其实没成
    if not ok:
        biz.warn(
            "⚠️ 媒体订阅执行失败：MediaHelp 没有接受这次执行。可能原因：订阅已被删除或 MediaHelp 服务异常。建议：在 MediaHelp 里确认这条订阅还在，再重试。",
            tmdb_id=tid,
            订阅=uuid,
            响应=str(detail or "")[:200],
        )
        await reply(user_error_text("执行"), final=True)
        return
    await reply("✅ 已触发执行", final=True)


async def _trigger_native_run(reply: Callable[..., Awaitable[None]], actor_id: str, ent: dict, uuid: str) -> None:
    try:
        receipt = await get_native_subscription_backend().run(library_actor("tg", actor_id), uuid, ent["revision"], uuid4().hex)
    except Exception as e:
        biz.warn("⚠️ 媒体订阅执行失败：触发订阅执行时发生异常。建议检查订阅状态与后端服务连通性。", 错误=str(e), exc_info=True)
        await reply(user_error_text("执行", e), final=True)
        return
    await reply(f"✅ 执行已受理（作业 {receipt['job_id']}）", final=True)


_TMDB_KEY_MISSING_TEXT = "⚠️ 未配置 TMDB_API_KEY（TMDB v3 API Key），无法搜索"
_TMDB_SEARCH_FAILURE_TEXT = {
    "missing_api_key": _TMDB_KEY_MISSING_TEXT,
    "authentication_failed": "⚠️ TMDB 拒绝了 TMDB_API_KEY（无效或已失效），无法搜索。请到配置页「TMDB」重新填写，点「测试 Key」确认",
    "rate_limited": "⚠️ TMDB 请求太频繁被限流了，请过一会儿再搜",
}
_TMDB_SEARCH_FAILURE_CAUSE = {
    "network_error": "连不上 TMDB",
    "service_unavailable": "TMDB 服务异常",
    "http_error": "TMDB 返回错误",
    "invalid_response": "TMDB 返回的数据不对",
}


def _tmdb_search_failure_text(exc: TmdbSearchError) -> str:
    reason = str(getattr(exc, "reason", "") or "")
    text = _TMDB_SEARCH_FAILURE_TEXT.get(reason)
    if text:
        return text
    return f"⚠️ TMDB 暂时搜不了（{_TMDB_SEARCH_FAILURE_CAUSE.get(reason, '搜索没有完成')}），请稍后再试"


async def _subscribe_single_hit(chat_id: int, user_id: int, query: str, candidate: dict) -> None:
    """/search 只有一个候选时直接订阅：原生后端受理，或者在 MediaHelp 建订阅任务。"""
    p = await build_subscribe_payload(
        tmdbid=(candidate.get("tmdb_id")),
        name=(candidate.get("title")),
        type=(candidate.get("media_type")),
        year=(candidate.get("year")),
        season=None,
        source_tag="🔍 搜索订阅",
        source_label="关键词",
        source_value=str(query or ""),
    )
    if native_selected():
        try:
            await ensure_native_from_payload(p, actor=library_actor("tg", str(user_id)))
        except MediaWorkflowError as exc:
            await tg_send_message(chat_id, f"⚠️ 原生订阅未受理：{exc.code}")
        else:
            await tg_send_message(chat_id, f"✅ 订阅已受理\n- TMDB：{p.tmdbid}\n- 标题：{p.name or ''}")
        return
    ok, detail = await create_mediahelp_sub_task(p)
    if ok:
        await tg_send_message(chat_id, f"✅ 已创建订阅\n- TMDB：{p.tmdbid}\n- 标题：{p.name or ''}")
    else:
        await tg_send_message(chat_id, f"⚠️ 创建订阅失败：{detail}")


async def handle_cmd_search(chat_id: int, user_id: int, query: str, *, do_subscribe: bool = True) -> None:
    q = (query or "").strip()
    if not q:
        await tg_send_message(chat_id, "用法：/search <关键词> 或 /s <关键词>")
        return

    # 缺 Key 时搜索恒为空，说明真实原因，别让用户以为只是没搜到
    if not str(getattr(get_settings(), "TMDB_API_KEY", "") or "").strip():
        await tg_send_message(chat_id, _TMDB_KEY_MISSING_TEXT)
        return

    # Search TMDB candidates；搜索失败（Key 无效、限流、连不上）会抛 TmdbSearchError，回一句原因，别说成「没找到」
    try:
        cands = await search_candidates_via_tmdb(q, max_candidates=8)
    except TmdbSearchError as exc:
        biz.warn("⚠️ TG /search 搜索 TMDB 失败：已把原因回给用户。建议：按原因检查 TMDB_API_KEY 或网络。", 原因=str(exc))
        await tg_send_message(chat_id, _tmdb_search_failure_text(exc))
        return
    if not cands:
        await tg_send_message(chat_id, "📭 未找到匹配的 TMDB 条目")
        return

    cands_dict = [
        {
            "tmdb_id": int(c.tmdb_id),
            "media_type": str(c.media_type),
            "title": c.title,
            "year": c.year,
            "rating": (c.extra or {}).get("rating") if isinstance(c.extra, dict) else None,
        }
        for c in cands
    ]

    lines = ["🔎 TMDB 搜索结果："]
    for i, c in enumerate(cands_dict):
        lines.append(format_candidate_line(i, c))

    if not do_subscribe:
        await tg_send_message(chat_id, "\n".join(lines))
        return

    if not native_selected() and not have_token():
        await tg_send_message(chat_id, mediahelp_need_config_or_relogin_msg())
        return

    # If only one hit, subscribe directly.
    if len(cands_dict) == 1:
        await _subscribe_single_hit(chat_id, user_id, q, cands_dict[0])
        return

    await asyncio.to_thread(init_db)
    token = await asyncio.to_thread(
        create_pending_choice,
        chat_id=chat_id,
        user_id=user_id,
        share_url=f"quick_sub:{q}",
        share_code="",
        receive_code="",
        season=None,
        evidence_title=str(q or ""),
        evidence_year=None,
        evidence_media_type=str((cands_dict[0].get("media_type") if isinstance(cands_dict, list) and cands_dict else "") or ""),
        candidates=cands_dict,
    )
    header = "🧩 请选择要订阅的条目：\n\n" + "\n".join(lines)
    kb = build_pick_keyboard(token, cands_dict)
    await tg_send_message(chat_id, header, reply_markup=kb)


def _parse_identity_token(token: str) -> tuple[str, int]:
    text = str(token).strip()
    match = re.fullmatch(r"([mt])?([0-9]+)", text)
    if not match:
        return "", 0
    return {"m": "movie", "t": "tv"}.get(match[1], ""), int(match[2])


def _identity_token(entry: dict, tmdb_id: int) -> str:
    return {"movie": "m", "tv": "t"}.get(entry_media_type(entry), "") + str(tmdb_id)


def _checked_callback(value: str) -> str:
    if len(value.encode("utf-8")) > 64:
        raise ValueError("Telegram callback_data exceeds 64 bytes")
    return value


def _subscription_menu_items() -> list[tuple[int, dict]]:
    result = []
    cache = get_subscriptions_snapshot() if native_selected() else SUB_CACHE
    for key, entry in cache.items():
        number = entry.get("tmdb_id") or (key[1] if isinstance(key, tuple) else key)
        result.append((int(number), entry))
    return result
