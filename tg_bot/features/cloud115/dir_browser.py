"""Cloud115 directory browser (Telegram UI + callbacks)."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from tg_bot.common.callback_guard import CALLBACK_GUARD
from tg_bot.common.outmsg import user_error_text
from tg_bot.common.session_manager import SESSION_MANAGER

from .browser_flow import build_path_text, cache_visible_folder_names, fetch_child_folders
from .flow_types import Cloud115DirCallbackContext

biz = get_biz_logger(__name__)


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _persistence_module():
    return import_module("tg_bot.features.cloud115.persistence")


def _menu_module():
    return import_module("tg_bot.common.menu")


def _tg_bot_api_module():
    return import_module("ports.tg_bot_api")


DIR_SCOPE = "115dir"
DIR_SESSION_TTL_SEC = 10 * 60


def _dir_cb_prefix() -> str:
    return str(_prefixes_module().CBPrefix.C115_DIR)


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_positive_int(value: Any, default: int) -> int:
    result = _safe_int(value, default)
    return result if result > 0 else default


def _dir_cleanup_sessions() -> None:
    try:
        SESSION_MANAGER.cleanup()
    except (AttributeError, RuntimeError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：会话管理器清理失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            原因=type(e).__name__,
        )


def _build_context(cb: Dict[str, Any]) -> Cloud115DirCallbackContext:
    data = str(cb.get("data") or "")
    qid = str(cb.get("id") or "")
    msg = cb.get("message") or {}
    chat = (msg.get("chat") or {}) if isinstance(msg, dict) else {}
    user = cb.get("from") or {}
    return Cloud115DirCallbackContext(
        qid=qid,
        data=data,
        chat_id=int(chat.get("id") or 0),
        message_id=int(msg.get("message_id") or 0),
        user_id=int(user.get("id") or 0) if isinstance(user, dict) else 0,
    )


def _cookie_missing_text() -> str:
    return "❌ 未配置 CLOUD115_COOKIE，请先 /lixian → 115 扫码登录"


async def _edit_dir_message(chat_id: int, message_id: int, text: str, *, clear_first: bool = False, reply_markup: Optional[dict] = None) -> None:
    tg_api = _tg_bot_api_module()
    if clear_first:
        try:
            await tg_api.tg_clear_keyboard(chat_id, message_id)
        except (OSError, RuntimeError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：清除键盘失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                message_id=message_id,
                原因=type(e).__name__,
            )
    await tg_api.tg_edit_message_kb(chat_id, message_id, text, reply_markup=reply_markup or {"inline_keyboard": []})


def _build_session_payload() -> Dict[str, Any]:
    return {"stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20}


def _build_dir_rows(*, token: str, stack: List[Dict[str, Any]], folders: List[Any], offset: int, page: int, total: int) -> List[List[Dict[str, str]]]:
    prefix = _dir_cb_prefix()
    rows: List[List[Dict[str, str]]] = [
        [
            {"text": "✅ 115 默认目录", "callback_data": f"{prefix}default:{token}"},
            {"text": "✅ 选当前目录", "callback_data": f"{prefix}pick:{token}"},
        ]
    ]
    nav_row: List[Dict[str, str]] = []
    if len(stack) > 1:
        nav_row.append({"text": "⬅️ 上一级", "callback_data": f"{prefix}up:{token}"})
    nav_row.append({"text": "⬅️ 返回 /lixian", "callback_data": f"{prefix}back:{token}"})
    rows.append(nav_row)
    for folder in folders[:20]:
        name = str(getattr(folder, "name", "") or "").strip() or str(getattr(folder, "file_id", "") or "")
        cid = int(getattr(folder, "file_id", 0) or 0)
        rows.append([{"text": ("📁 " + name)[:64], "callback_data": f"{prefix}open:{token}:{cid}"}])
    pg_row: List[Dict[str, str]] = []
    if offset > 0:
        pg_row.append({"text": "⬅️ 上一页", "callback_data": f"{prefix}prev:{token}"})
    if (offset + page) < int(total or 0):
        pg_row.append({"text": "➡️ 下一页", "callback_data": f"{prefix}next:{token}"})
    if pg_row:
        rows.append(pg_row)
    return rows


def _build_dir_head(*, stack: List[Dict[str, Any]], offset: int, page: int) -> str:
    return (
        "📁 选择离线保存目录\n"
        f"默认：{_persistence_module()._current_dir_label()}\n"
        f"当前位置：{build_path_text(stack)}｜第 {offset // page + 1} 页\n\n"
        "点击文件夹进入；点“✅ 选当前目录”保存为默认。"
    )


async def _render_dir_browser(chat_id: int, user_id: int, message_id: int, token: str) -> None:
    tg_api = _tg_bot_api_module()
    cookie = _persistence_module().current_cloud115_cookie()
    if not cookie:
        await _edit_dir_message(chat_id, message_id, _cookie_missing_text(), clear_first=True)
        return
    item = SESSION_MANAGER.get_item(DIR_SCOPE, token, touch=True)
    if not item:
        await _edit_dir_message(chat_id, message_id, "⏱️ 目录会话已过期，请重新打开目录选择", clear_first=True)
        return
    meta = item.data or {}
    stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
    current_cid = _safe_int((stack[-1] or {}).get("cid") or 0)
    offset = _safe_int(meta.get("offset") or 0)
    page = _safe_positive_int(meta.get("page") or 20, 20)
    try:
        folders, total = await fetch_child_folders(cookie=cookie, current_cid=current_cid, offset=offset, page=page)
    except Exception as e:
        biz.warn("⚠️ 获取 115 目录失败：拉取子目录列表时发生异常。建议检查 cookie 与网络连通性。", 错误=str(e), exc_info=True)
        await tg_api.tg_edit_message_kb(chat_id, message_id, user_error_text("获取目录", e))
        return
    cache_visible_folder_names(meta, folders)
    await tg_api.tg_edit_message_kb(
        chat_id,
        message_id,
        _build_dir_head(stack=stack, offset=offset, page=page),
        reply_markup={"inline_keyboard": _build_dir_rows(token=token, stack=stack, folders=folders, offset=offset, page=page, total=total)},
    )


async def _start_dir_browser(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    tg_api = _tg_bot_api_module()
    _dir_cleanup_sessions()
    token = SESSION_MANAGER.create(
        DIR_SCOPE,
        chat_id=int(chat_id),
        user_id=int(user_id),
        message_id=int(edit_message_id or 0),
        data=_build_session_payload(),
        ttl_sec=int(DIR_SESSION_TTL_SEC),
        sliding=True,
    )
    if edit_message_id:
        await _render_dir_browser(chat_id, user_id, edit_message_id, token)
        return
    cookie = _persistence_module().current_cloud115_cookie()
    if not cookie:
        await tg_api.tg_send_message(chat_id, _cookie_missing_text())
        return
    folders, total = await fetch_child_folders(cookie=cookie, current_cid=0, offset=0, page=20)
    item = SESSION_MANAGER.get_item(DIR_SCOPE, token, touch=True)
    if item:
        cache_visible_folder_names(item.data, folders)
    head = _build_dir_head(stack=[{"cid": 0, "name": "根目录"}], offset=0, page=20)
    rows = _build_dir_rows(token=token, stack=[{"cid": 0, "name": "根目录"}], folders=folders, offset=0, page=20, total=total)
    await tg_api.tg_send_message(chat_id, head, reply_markup={"inline_keyboard": rows})


def _parse_action(data: str) -> tuple[str, str, str]:
    prefix = _dir_cb_prefix()
    if not data.startswith(prefix):
        return "", "", ""
    rest = data[len(prefix) :]
    if ":" not in rest:
        return "", "", ""
    action, remain = rest.split(":", 1)
    token = (remain.split(":", 1)[0] or "").strip()
    return action, token, remain


async def _guarded_dir_action(ctx: Cloud115DirCallbackContext, *, action: str, ttl_sec: float, handler) -> None:
    tg_api = _tg_bot_api_module()
    guard_key = f"115dir:{ctx.chat_id}:{ctx.message_id}:{action}"
    async with CALLBACK_GUARD.guard(guard_key, ttl_sec=ttl_sec) as ok:
        if not ok:
            await tg_api.tg_answer_callback(ctx.qid, "处理中，请勿重复点击")
            return
        await handler()


async def _handle_dir_default(ctx: Cloud115DirCallbackContext, token: str) -> None:
    tg_api = _tg_bot_api_module()
    ok = await _persistence_module().persist_cloud115_dir_async("0")
    await tg_api.tg_answer_callback(ctx.qid, "已恢复默认目录" if ok else "保存失败")
    await _render_dir_browser(ctx.chat_id, ctx.user_id, ctx.message_id, token)


async def _handle_dir_pick(ctx: Cloud115DirCallbackContext, token: str, meta: Dict[str, Any]) -> None:
    tg_api = _tg_bot_api_module()
    stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
    cid = _safe_int((stack[-1] or {}).get("cid") or 0)
    path_txt = build_path_text(stack)
    ok = await _persistence_module().persist_cloud115_dir_async(str(cid), dir_name=path_txt)
    await tg_api.tg_answer_callback(ctx.qid, "已保存" if ok else "保存失败")
    await _render_dir_browser(ctx.chat_id, ctx.user_id, ctx.message_id, token)


async def _handle_dir_up(ctx: Cloud115DirCallbackContext, token: str, meta: Dict[str, Any]) -> None:
    stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
    if len(stack) > 1:
        stack.pop()
        meta["stack"] = stack
        meta["offset"] = 0
    await _render_dir_browser(ctx.chat_id, ctx.user_id, ctx.message_id, token)


async def _handle_dir_page(ctx: Cloud115DirCallbackContext, token: str, meta: Dict[str, Any], action: str) -> None:
    offset = _safe_int(meta.get("offset") or 0)
    page = _safe_positive_int(meta.get("page") or 20, 20)
    meta["offset"] = offset + page if action == "next" else max(0, offset - page)
    await _render_dir_browser(ctx.chat_id, ctx.user_id, ctx.message_id, token)


async def _handle_dir_open(ctx: Cloud115DirCallbackContext, token: str, meta: Dict[str, Any], remain: str) -> None:
    tg_api = _tg_bot_api_module()
    parts = remain.split(":")
    if len(parts) < 2:
        await tg_api.tg_answer_callback(ctx.qid, "无效目录")
        return
    cid = _safe_int(parts[1] or 0)
    if cid <= 0:
        await tg_api.tg_answer_callback(ctx.qid, "无效目录")
        return
    name_map = meta.get("name_map") or {}
    stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
    stack.append({"cid": cid, "name": str(name_map.get(str(cid)) or "").strip() or str(cid)})
    meta["stack"] = stack
    meta["offset"] = 0
    await _render_dir_browser(ctx.chat_id, ctx.user_id, ctx.message_id, token)


async def _process_115dir_callback(cb: Dict[str, Any]) -> None:
    tg_api = _tg_bot_api_module()
    ctx = _build_context(cb)
    action, token, remain = _parse_action(ctx.data)
    if not action:
        return
    if not token:
        await tg_api.tg_answer_callback(ctx.qid, "无效操作")
        return

    async def _show_expired() -> None:
        # 只在会话真过期时改消息：别人点的、已处理的由 require_callback 回提示，不碰发起人的目录浏览
        try:
            await tg_api.tg_edit_message_clear_kb(ctx.chat_id, ctx.message_id, "⏱️ 目录会话已过期，请重新打开目录选择")
        except (OSError, RuntimeError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：编辑消息失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                message_id=ctx.message_id,
                原因=type(e).__name__,
            )

    meta = await SESSION_MANAGER.require_callback(
        DIR_SCOPE,
        token,
        chat_id=ctx.chat_id,
        user_id=ctx.user_id,
        message_id=ctx.message_id,
        qid=ctx.qid,
        answer_cb=tg_api.tg_answer_callback,
        clear_keyboard=tg_api.tg_clear_keyboard,
        expire_text="目录会话已过期，请重新打开",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
        on_expired=_show_expired,
    )
    if not meta:
        return
    if action == "back":
        await _menu_module()._send_lixian_menu(ctx.chat_id, ctx.user_id, edit_message_id=ctx.message_id)
        return
    handlers = {
        "default": (8.0, lambda: _handle_dir_default(ctx, token)),
        "pick": (15.0, lambda: _handle_dir_pick(ctx, token, meta)),
        "up": (2.0, lambda: _handle_dir_up(ctx, token, meta)),
        "next": (2.0, lambda: _handle_dir_page(ctx, token, meta, action)),
        "prev": (2.0, lambda: _handle_dir_page(ctx, token, meta, action)),
        "open": (2.0, lambda: _handle_dir_open(ctx, token, meta, remain)),
    }
    if action not in handlers:
        await tg_api.tg_answer_callback(ctx.qid, "未知操作")
        return
    ttl_sec, handler = handlers[action]
    await _guarded_dir_action(ctx, action=action, ttl_sec=ttl_sec, handler=handler)
