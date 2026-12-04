"""Cloud115 one-shot directory picker for each offline submission."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from integrations.cloud115.extract import _offline_key as _cloud115_offline_key
from tg_bot.common.callback_guard import CALLBACK_GUARD
from tg_bot.common.session_manager import SESSION_MANAGER

from .browser_flow import build_path_text, cache_visible_folder_names, fetch_child_folders
from .flow_types import Cloud115OffdirContext

biz = get_biz_logger(__name__)


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _persistence_module():
    return import_module("tg_bot.features.cloud115.persistence")


def _offline_submit_module():
    return import_module("tg_bot.features.cloud115.offline_submit")


def _callback_flows_module():
    return import_module("tg_bot.features.cloud115.callback_flows")


def _tg_bot_api_module():
    return import_module("ports.tg_bot_api")


OFFDIR_SCOPE = "115offdir"
OFFDIR_SESSION_TTL_SEC = 10 * 60


def _offdir_cb_prefix() -> str:
    return str(_prefixes_module().CBPrefix.C115_OFFDIR)


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_positive_int(value: Any, default: int) -> int:
    result = _safe_int(value, default)
    return result if result > 0 else default


def _build_context(cb: Dict[str, Any]) -> Cloud115OffdirContext:
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    user = cb.get("from") or {}
    return Cloud115OffdirContext(
        qid=str(cb.get("id") or ""),
        data=str(cb.get("data") or ""),
        chat_id=int(chat.get("id") or 0),
        message_id=int(msg.get("message_id") or 0),
        user_id=int(user.get("id") or 0),
    )


def _merge_urls(old_urls: List[str], add_urls: List[str]) -> List[str]:
    merged: List[str] = []
    seen: set[str] = set()
    for url in old_urls + add_urls:
        key = _cloud115_offline_key(url)
        if not key or key in seen:
            continue
        seen.add(key)
        merged.append(url)
    return merged


async def start_offdir_picker(
    chat_id: int,
    user_id: int,
    urls: List[str],
    *,
    edit_message_id: Optional[int] = None,
) -> Optional[int]:
    try:
        SESSION_MANAGER.cleanup()
    except (AttributeError, RuntimeError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：会话管理器清理失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            原因=type(e).__name__,
        )
    try:
        item = SESSION_MANAGER.find_active_by_owner(OFFDIR_SCOPE, chat_id=int(chat_id), user_id=int(user_id))
    except Exception:
        biz.detail(
            "ℹ️ 查找目录选择会话失败：无法检测是否已有目录选择界面。可能原因：会话存储异常或并发冲突。影响：可能会重复弹出目录选择界面",
            exc_info=True,
        )
        item = None
    if item and int(getattr(item, "message_id", 0) or 0) > 0:
        meta = item.data or {}
        meta["urls"] = _merge_urls(list(meta.get("urls") or []), list(urls or []))
        item.data = meta
        try:
            SESSION_MANAGER.get_item(OFFDIR_SCOPE, item.token, touch=True)
        except Exception:
            biz.detail(
                "ℹ️ 更新目录选择会话失败：无法保存追加后的离线链接列表。可能原因：会话存储异常或数据库写入失败。影响：目录选择界面可能不会显示最新数量",
                exc_info=True,
            )
        biz.ok("✅ 已将新的离线链接追加到同一个目录选择界面", 新增条数=len(urls or []), 合并后总数=len(meta["urls"]))
        return await _render_offdir_browser(chat_id, user_id, edit_message_id=int(item.message_id), token=str(item.token))
    token = SESSION_MANAGER.create(
        OFFDIR_SCOPE,
        chat_id=int(chat_id),
        user_id=int(user_id),
        message_id=int(edit_message_id or 0),
        data={"urls": list(urls or []), "stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20},
        ttl_sec=int(OFFDIR_SESSION_TTL_SEC),
        sliding=True,
    )
    return await _render_offdir_browser(chat_id, user_id, edit_message_id=edit_message_id, token=token)


def _cookie_missing_text() -> str:
    return "❌ 未配置 CLOUD115_COOKIE，请先 /lixian → 115 扫码登录"


async def _reply_offdir_message(chat_id: int, *, edit_message_id: Optional[int], text: str, clear_first: bool = False) -> bool:
    tg_api = _tg_bot_api_module()
    if edit_message_id:
        if clear_first:
            try:
                await tg_api.tg_clear_keyboard(chat_id, int(edit_message_id))
            except (OSError, RuntimeError) as e:
                biz.warn_once(
                    "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    message_id=edit_message_id,
                    原因=type(e).__name__,
                )
        try:
            edit_ok = await tg_api.tg_edit_message_kb(chat_id, int(edit_message_id), text, reply_markup={"inline_keyboard": []})
        except (OSError, RuntimeError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：编辑消息失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                message_id=edit_message_id,
                原因=type(e).__name__,
            )
            return False
        return edit_ok is True
    await tg_api.tg_send_message(chat_id, text)
    return True


def _build_offdir_rows(
    *,
    token: str,
    stack: List[Dict[str, Any]],
    folders: List[Any],
    current_cid: int,
    offset: int,
    page: int,
    total: int,
) -> List[List[Dict[str, str]]]:
    prefix = _offdir_cb_prefix()
    rows: List[List[Dict[str, str]]] = [
        [
            {"text": "✅ 选当前目录(本次)", "callback_data": f"{prefix}pick:{token}"},
            {"text": "⚙️ 使用默认目录", "callback_data": f"{prefix}default:{token}"},
        ],
        [{"text": "❌ 取消", "callback_data": f"{prefix}cancel:{token}"}],
    ]
    nav_row: List[Dict[str, str]] = []
    if len(stack) > 1:
        nav_row.append({"text": "⬅️ 上一级", "callback_data": f"{prefix}up:{token}"})
    if current_cid != 0:
        nav_row.append({"text": "🏠 根目录", "callback_data": f"{prefix}root:{token}"})
    if offset > 0:
        nav_row.append({"text": "⬅️ 上一页", "callback_data": f"{prefix}prev:{token}"})
    if int(total or 0) > (offset + page):
        nav_row.append({"text": "➡️ 下一页", "callback_data": f"{prefix}next:{token}"})
    if nav_row:
        rows.append(nav_row)
    for folder in folders[:page]:
        name = str(getattr(folder, "name", "") or "").strip() or str(getattr(folder, "file_id", "") or "")
        cid = int(getattr(folder, "file_id", 0) or 0)
        if cid <= 0:
            continue
        rows.append([{"text": ("📁 " + name)[:64], "callback_data": f"{prefix}open:{token}:{cid}"}])
    return rows


async def _render_offdir_browser(chat_id: int, user_id: int, *, edit_message_id: Optional[int], token: str) -> Optional[int]:
    tg_api = _tg_bot_api_module()
    cookie = _persistence_module().current_cloud115_cookie()
    if not cookie:
        rendered = await _reply_offdir_message(
            chat_id,
            edit_message_id=edit_message_id,
            text=_cookie_missing_text(),
            clear_first=bool(edit_message_id),
        )
        return int(edit_message_id) if rendered and edit_message_id else None
    item = SESSION_MANAGER.get_item(OFFDIR_SCOPE, token, touch=True)
    if not item:
        rendered = await _reply_offdir_message(
            chat_id,
            edit_message_id=edit_message_id,
            text="⏱️ 会话已过期，请重新提交",
            clear_first=bool(edit_message_id),
        )
        return int(edit_message_id) if rendered and edit_message_id else None
    meta = item.data or {}
    urls = meta.get("urls") or []
    stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
    current_cid = _safe_int((stack[-1] or {}).get("cid") or 0)
    offset = _safe_int(meta.get("offset") or 0)
    page = _safe_positive_int(meta.get("page") or 20, 20)
    try:
        folders, total = await fetch_child_folders(cookie=cookie, current_cid=current_cid, offset=offset, page=page)
    except Exception as e:
        rendered = await _reply_offdir_message(chat_id, edit_message_id=edit_message_id, text=f"❌ 获取目录失败：{e}")
        return int(edit_message_id) if rendered and edit_message_id else None
    if edit_message_id and SESSION_MANAGER.get_item(OFFDIR_SCOPE, token, touch=False) is None:
        # 等目录列表期间用户点了提交 / 取消：这条消息已经归「正在提交…」或回执，不能再把目录清单画回去
        return None
    cache_visible_folder_names(meta, folders)
    head = (
        "📂 请选择本次离线任务保存目录\n"
        f"🔗 本次：{len(urls)} 条\n"
        f"📍 当前：{build_path_text(stack)}｜第 {offset // page + 1} 页\n\n"
        "点击文件夹进入；点“✅ 选当前目录(本次)”立即提交。"
    )
    rows = _build_offdir_rows(token=token, stack=stack, folders=folders, current_cid=current_cid, offset=offset, page=page, total=total)
    if edit_message_id:
        edit_ok = await tg_api.tg_edit_message_kb(chat_id, int(edit_message_id), head, reply_markup={"inline_keyboard": rows})
        return int(edit_message_id) if edit_ok is True else None
    else:
        await tg_api.tg_send_message(chat_id, head, reply_markup={"inline_keyboard": rows})
        return None


def _parse_action(data: str) -> tuple[str, str, List[str]]:
    prefix = _offdir_cb_prefix()
    if not data.startswith(prefix):
        return "", "", []
    parts = data[len(prefix) :].split(":")
    action = parts[0] if parts else ""
    token = parts[1] if len(parts) >= 2 else ""
    return action, token, parts


async def _run_submit_result(chat_id: int, message_id: int, text: str, urls: List[str], *, user_id: int, wp_path_id_override: Optional[int]) -> None:
    tg_api = _tg_bot_api_module()
    try:
        await tg_api.tg_clear_keyboard(chat_id, message_id)
    except (OSError, RuntimeError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            message_id=message_id,
            原因=type(e).__name__,
        )
    # 先把占位消息更新为"正在提交…"作为即时反馈。
    await tg_api.tg_edit_message_kb(chat_id, message_id, text, reply_markup={"inline_keyboard": []})
    msgs = await _offline_submit_module().handle_cloud115_offline(
        chat_id,
        urls,
        wp_path_id_override=wp_path_id_override,
        user_id=user_id,
    )
    # 首条回执覆盖占位消息（复用同一条），其余才新发，避免遗留一条"正在提交…"气泡 + 回执卡片的双消息。
    pending = list(msgs or [])
    if message_id and pending:
        first, pending = pending[0], pending[1:]
        await _render_submit_receipt(tg_api, chat_id, message_id, first)
    for msg in pending:
        await tg_api.tg_send_message_ret(chat_id, msg.text, reply_markup=msg.reply_markup)


async def _render_submit_receipt(tg_api: Any, chat_id: int, message_id: int, first: Any) -> None:
    """首条回执写回占位消息。编辑结果说不准（返回 None）时任务已经提交了：改发一条新回执、删掉占位消息，
    不然占位消息可能一直停在「正在提交…」，用户以为没提交又点一次。"""
    if first.reply_markup:
        edit_ok = await tg_api.tg_edit_message_kb(chat_id, message_id, first.text, reply_markup=first.reply_markup)
    else:
        edit_ok = await tg_api.tg_edit_message(chat_id, message_id, first.text)
    if edit_ok is not None:
        return
    sent_mid = await tg_api.tg_send_message_ret(chat_id, first.text, reply_markup=first.reply_markup)
    if not sent_mid:
        biz.warn_once(
            "⚠️ 离线回执编辑结果不明，改发新回执也没发出去：任务已经提交，占位消息可能还停在「正在提交…」。建议：用 /queue 看离线队列，不要重复提交。",
            key=f"cloud115:offdir_receipt_resend_failed:{chat_id}:{message_id}",
            chat_id=int(chat_id),
            message_id=int(message_id),
        )
        return
    biz.warn_once(
        "⚠️ 离线回执编辑结果不明：已改发一条新回执，接着删掉占位消息（它可能已经改成回执，也可能还停在「正在提交…」）。无需操作。",
        key=f"cloud115:offdir_receipt_resent:{chat_id}:{message_id}",
        chat_id=int(chat_id),
        message_id=int(message_id),
        new_message_id=int(sent_mid),
    )
    if int(sent_mid) != int(message_id):
        await _delete_replaced_placeholder(tg_api, chat_id, message_id, int(sent_mid))


async def _delete_replaced_placeholder(tg_api: Any, chat_id: int, message_id: int, new_message_id: int) -> None:
    try:
        await tg_api.tg_delete_message(chat_id, message_id)
    except Exception:
        biz.warn_once(
            "⚠️ 改发离线回执后删除占位消息失败：聊天里会多一条旧消息，以新发的那条回执为准；不影响已经提交的任务，不要重复提交。",
            key=f"cloud115:offdir_receipt_resent_delete_failed:{chat_id}:{message_id}",
            chat_id=int(chat_id),
            message_id=int(message_id),
            new_message_id=int(new_message_id),
            exc_info=True,
        )


async def _guarded_offdir_action(ctx: Cloud115OffdirContext, *, action: str, ttl_sec: float, handler) -> None:
    tg_api = _tg_bot_api_module()
    guard_key = f"115offdir:{ctx.chat_id}:{ctx.message_id}:{action}"
    if action in {"next", "prev", "up", "root", "open"}:
        guard_key = f"115offdir_nav:{ctx.chat_id}:{ctx.message_id}:{action}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=ttl_sec) as ok:
        if not ok:
            await tg_api.tg_answer_callback(ctx.qid, "处理中，请勿重复点击")
            return
        await handler()


def _resolve_offdir_handler(ctx: Cloud115OffdirContext, *, token: str, parts: List[str], meta: Dict[str, Any], action: str):
    tg_api = _tg_bot_api_module()

    async def handle_cancel() -> None:
        SESSION_MANAGER.pop(OFFDIR_SCOPE, token)
        await tg_api.tg_answer_callback(ctx.qid, "已取消")
        try:
            await tg_api.tg_clear_keyboard(ctx.chat_id, ctx.message_id)
        except (OSError, RuntimeError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                message_id=ctx.message_id,
                原因=type(e).__name__,
            )
        await tg_api.tg_edit_message_kb(
            ctx.chat_id,
            ctx.message_id,
            "❌ 已取消本次离线提交",
            reply_markup={"inline_keyboard": []},
        )

    async def handle_default() -> None:
        urls = list(meta.get("urls") or [])
        SESSION_MANAGER.pop(OFFDIR_SCOPE, token)
        await tg_api.tg_answer_callback(ctx.qid, "使用默认目录")
        await _run_submit_result(ctx.chat_id, ctx.message_id, "📥 已选择默认目录，正在提交…", urls, user_id=ctx.user_id, wp_path_id_override=None)

    async def handle_pick() -> None:
        urls = list(meta.get("urls") or [])
        stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
        current_cid = _safe_int((stack[-1] or {}).get("cid") or 0)
        SESSION_MANAGER.pop(OFFDIR_SCOPE, token)
        await tg_api.tg_answer_callback(ctx.qid, "已选择目录")
        await _run_submit_result(
            ctx.chat_id,
            ctx.message_id,
            f"📥 已选择目录：{build_path_text(stack)} (cid={current_cid})，正在提交…",
            urls,
            user_id=ctx.user_id,
            wp_path_id_override=(current_cid if current_cid > 0 else None),
        )

    async def handle_page() -> None:
        page = _safe_positive_int(meta.get("page") or 20, 20)
        offset = _safe_int(meta.get("offset") or 0)
        meta["offset"] = offset + page if action == "next" else max(0, offset - page)
        await tg_api.tg_answer_callback(ctx.qid, "翻页")
        await _render_offdir_browser(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id, token=token)

    async def handle_up() -> None:
        stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
        if len(stack) > 1:
            stack.pop()
            meta["stack"] = stack
        meta["offset"] = 0
        await tg_api.tg_answer_callback(ctx.qid, "上一级")
        await _render_offdir_browser(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id, token=token)

    async def handle_root() -> None:
        meta["stack"] = [{"cid": 0, "name": "根目录"}]
        meta["offset"] = 0
        await tg_api.tg_answer_callback(ctx.qid, "根目录")
        await _render_offdir_browser(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id, token=token)

    async def handle_open() -> None:
        if len(parts) < 3:
            await tg_api.tg_answer_callback(ctx.qid, "无效目录")
            return
        cid = _safe_int(parts[2] or 0)
        if cid <= 0:
            await tg_api.tg_answer_callback(ctx.qid, "无效目录")
            return
        name_map = meta.get("name_map") or {}
        stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
        stack.append({"cid": cid, "name": str(name_map.get(str(cid)) or "").strip() or str(cid)})
        meta["stack"] = stack
        meta["offset"] = 0
        await tg_api.tg_answer_callback(ctx.qid, "打开")
        await _render_offdir_browser(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id, token=token)

    return {
        "cancel": (1.0, handle_cancel),
        "default": (300.0, handle_default),
        "pick": (300.0, handle_pick),
        "next": (1.8, handle_page),
        "prev": (1.8, handle_page),
        "up": (1.8, handle_up),
        "root": (1.8, handle_root),
        "open": (1.8, handle_open),
    }.get(action)


async def _process_115offdir_callback_impl(cb: Dict[str, Any]) -> None:
    tg_api = _tg_bot_api_module()
    ctx = _build_context(cb)
    action, token, parts = _parse_action(ctx.data)
    if not action:
        return
    meta = await SESSION_MANAGER.require_callback(
        OFFDIR_SCOPE,
        token,
        chat_id=ctx.chat_id,
        user_id=ctx.user_id,
        message_id=ctx.message_id,
        qid=ctx.qid,
        answer_cb=tg_api.tg_answer_callback,
        clear_keyboard=tg_api.tg_clear_keyboard,
        expire_text="已过期",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
    )
    if not meta:
        return
    handler_config = _resolve_offdir_handler(ctx, token=token, parts=parts, meta=meta, action=action)
    if handler_config is None:
        await tg_api.tg_answer_callback(ctx.qid, "未知操作")
        return
    ttl_sec, handler = handler_config
    await _guarded_offdir_action(ctx, action=action, ttl_sec=ttl_sec, handler=handler)


async def _process_115offdir_callback(cb: Dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115offdir_callback(cb)
