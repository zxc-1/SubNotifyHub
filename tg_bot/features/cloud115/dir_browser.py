from __future__ import annotations

"""Cloud115 directory browser (Telegram UI + callbacks).

Refactored out of `tg_bot/cloud115_flow_part2.py`.

IMPORTANT: Keep callback_data formats, session scopes, and TTL behavior unchanged.
"""
import logging
from core.logging import get_biz_logger
biz = get_biz_logger(__name__)


from typing import Any, Dict, List, Optional

from . import service as core
from tg_bot.common.session_manager import SESSION_MANAGER
from tg_bot.common.callback_guard import CALLBACK_GUARD


def _dir_cleanup_sessions() -> None:
    # Unified cleanup lives in SessionManager.
    try:
        SESSION_MANAGER.cleanup()
    except (RuntimeError, AttributeError) as e:
        biz.detail("会话管理器清理失败（已忽略）", reason=type(e).__name__)


async def _start_dir_browser(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    _dir_cleanup_sessions()
    token = SESSION_MANAGER.create(
        core._DIR_SCOPE,
        chat_id=int(chat_id),
        user_id=int(user_id),
        message_id=int(edit_message_id or 0),
        data={
            "stack": [{"cid": 0, "name": "根目录"}],
            "name_map": {},
            "offset": 0,
            "page": 20,
        },
        ttl_sec=int(core._DIR_SESSION_TTL_SEC),
        sliding=True,
    )
    if edit_message_id:
        await _render_dir_browser(chat_id, user_id, edit_message_id, token)
        return

    s = core.get_settings()
    cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
    if not cookie:
        await core.tg_send_message(chat_id, "❌ 未配置 CLOUD115_COOKIE，请先 /lixian → 115 扫码登录")
        return

    timeout = float(getattr(s, 'CLOUD115_API_TIMEOUT_SEC', 30.0) or 30.0)
    cl = core.Cloud115Client(cookie, timeout=timeout)
    try:
        folders, total = await cl.list_child_folders(0, offset=0, limit=20)
    finally:
        try:
            await cl.close()
        except Exception:
            biz.detail("异常已抑制", exc_info=True)

    # cache visible folder names for callbacks
    try:
        it0 = SESSION_MANAGER.get_item(core._DIR_SCOPE, token, touch=True)
        nm = (it0.data if it0 else {}).get("name_map") or {}
        for it in folders[:200]:
            cid2 = int(getattr(it, "file_id", 0) or 0)
            name2 = str(getattr(it, "name", "") or "").strip()
            if cid2 > 0 and name2:
                nm[str(cid2)] = name2
        if it0:
            it0.data["name_map"] = nm
    except Exception:
        biz.detail("异常已抑制", exc_info=True)

    sel = core._current_dir_label()
    head = (
        "📁 选择离线保存目录\n"
        f"默认：{sel}\n"
        "当前位置：根目录｜第 1 页\n\n"
        "点击文件夹进入；点“✅ 选当前目录”保存为默认。"
    )

    rows: List[List[Dict[str, str]]] = []
    rows.append(
        [
            {"text": "✅ 115 默认目录", "callback_data": f"{core._DIR_CB_PREFIX}default:{token}"},
            {"text": "✅ 选当前目录", "callback_data": f"{core._DIR_CB_PREFIX}pick:{token}"},
        ]
    )
    rows.append([
        {"text": "⬅️ 返回 /lixian", "callback_data": f"{core._DIR_CB_PREFIX}back:{token}"},
    ])
    for it in folders[:20]:
        name = str(getattr(it, "name", "") or "").strip() or str(getattr(it, "file_id", "") or "")
        cid = int(getattr(it, "file_id", 0) or 0)
        rows.append([
            {"text": ("📁 " + name)[:64], "callback_data": f"{core._DIR_CB_PREFIX}open:{token}:{cid}"}
        ])
    if int(total or 0) > 20:
        rows.append([{"text": "➡️ 下一页", "callback_data": f"{core._DIR_CB_PREFIX}next:{token}"}])

    await core.tg_send_message(chat_id, head, reply_markup={"inline_keyboard": rows})


async def _render_dir_browser(chat_id: int, user_id: int, message_id: int, token: str) -> None:
    s = core.get_settings()
    cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
    if not cookie:
        try:
            await core.tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, OSError) as e:
            biz.detail("清除键盘失败（已忽略）", message_id=message_id, reason=type(e).__name__)
        await core.tg_edit_message_kb(
            chat_id,
            message_id,
            "❌ 未配置 CLOUD115_COOKIE，请先 /lixian → 115 扫码登录",
            reply_markup={"inline_keyboard": []},
        )
        return

    it_s = SESSION_MANAGER.get_item(core._DIR_SCOPE, token, touch=True)
    if not it_s:
        try:
            await core.tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, OSError) as e:
            biz.detail("清除键盘失败（已忽略）", message_id=message_id, reason=type(e).__name__)
        await core.tg_edit_message_kb(
            chat_id,
            message_id,
            "⏱️ 目录会话已过期，请重新打开目录选择",
            reply_markup={"inline_keyboard": []},
        )
        return
    meta = it_s.data or {}
    stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
    cur_cid = int((stack[-1] or {}).get("cid") or 0)
    offset = int(meta.get("offset") or 0)
    page = int(meta.get("page") or 20)

    timeout = float(getattr(s, 'CLOUD115_API_TIMEOUT_SEC', 30.0) or 30.0)
    cl = core.Cloud115Client(cookie, timeout=timeout)
    try:
        folders, total = await cl.list_child_folders(cur_cid, offset=offset, limit=page)
    except Exception as e:
        await core.tg_edit_message_kb(chat_id, message_id, f"❌ 获取目录失败：{e}")
        return
    finally:
        try:
            await cl.close()
        except Exception:
            biz.detail("异常已抑制", exc_info=True)

    # cache visible folder names for callbacks
    try:
        nm = meta.get("name_map") or {}
        for it in folders[:200]:
            cid2 = int(getattr(it, "file_id", 0) or 0)
            name2 = str(getattr(it, "name", "") or "").strip()
            if cid2 > 0 and name2:
                nm[str(cid2)] = name2
        meta["name_map"] = nm
    except Exception:
        biz.detail("异常已抑制", exc_info=True)

    sel = core._current_dir_label()

    path_txt = " / ".join(
        [
            str((x or {}).get("name") or "").strip()
            for x in (stack or [])
            if str((x or {}).get("name") or "").strip()
        ]
    ) or "根目录"
    head = (
        "📁 选择离线保存目录\n"
        f"默认：{sel}\n"
        f"当前位置：{path_txt}｜第 {offset // page + 1} 页\n\n"
        "点击文件夹进入；点“✅ 选当前目录”保存为默认。"
    )

    rows: List[List[Dict[str, str]]] = []
    rows.append(
        [
            {"text": "✅ 115 默认目录", "callback_data": f"{core._DIR_CB_PREFIX}default:{token}"},
            {"text": "✅ 选当前目录", "callback_data": f"{core._DIR_CB_PREFIX}pick:{token}"},
        ]
    )
    nav_row: List[Dict[str, str]] = []
    if len(stack) > 1:
        nav_row.append({"text": "⬅️ 上一级", "callback_data": f"{core._DIR_CB_PREFIX}up:{token}"})
    nav_row.append({"text": "⬅️ 返回 /lixian", "callback_data": f"{core._DIR_CB_PREFIX}back:{token}"})
    rows.append(nav_row)

    for it in folders[:20]:
        name = str(getattr(it, "name", "") or "").strip() or str(getattr(it, "file_id", "") or "")
        cid = int(getattr(it, "file_id", 0) or 0)
        rows.append([
            {"text": ("📁 " + name)[:64], "callback_data": f"{core._DIR_CB_PREFIX}open:{token}:{cid}"}
        ])

    # pagination
    pg_row: List[Dict[str, str]] = []
    if offset > 0:
        pg_row.append({"text": "⬅️ 上一页", "callback_data": f"{core._DIR_CB_PREFIX}prev:{token}"})
    if (offset + page) < int(total or 0):
        pg_row.append({"text": "➡️ 下一页", "callback_data": f"{core._DIR_CB_PREFIX}next:{token}"})
    if pg_row:
        rows.append(pg_row)

    await core.tg_edit_message_kb(chat_id, message_id, head, reply_markup={"inline_keyboard": rows})


async def _process_115dir_callback(cb: Dict[str, Any]) -> None:
    data = str(cb.get("data") or "")
    qid = str(cb.get("id") or "")
    msg = cb.get("message") or {}
    chat = (msg.get("chat") or {}) if isinstance(msg, dict) else {}
    chat_id = int(chat.get("id") or 0)
    message_id = int(msg.get("message_id") or 0)
    user = cb.get("from") or {}
    user_id = int(user.get("id") or 0) if isinstance(user, dict) else 0

    if not data.startswith(core._DIR_CB_PREFIX):
        return
    rest = data[len(core._DIR_CB_PREFIX) :]
    if ":" not in rest:
        await core.tg_answer_callback(qid, "无效操作")
        return
    action, remain = rest.split(":", 1)
    token = (remain.split(":", 1)[0] or "").strip()

    meta = await SESSION_MANAGER.require_callback(
        core._DIR_SCOPE,
        token,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        qid=qid,
        answer_cb=core.tg_answer_callback,
        clear_keyboard=core.tg_clear_keyboard,
        expire_text="目录会话已过期，请重新打开",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
    )
    if not meta:
        try:
            await core.tg_edit_message_clear_kb(chat_id, message_id, "⏱️ 目录会话已过期，请重新打开目录选择")
        except (RuntimeError, OSError) as e:
            biz.detail("编辑消息失败（已忽略）", message_id=message_id, reason=type(e).__name__)
        return

    if action == "back":
        await core._send_lixian_menu(chat_id, user_id, edit_message_id=message_id)
        return

    if action == "default":
        guard_key = "115dir:%s:%s:%s" % (chat_id, message_id, action)
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=8.0) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            # clear custom dir
            ok = await core.persist_cloud115_dir_async("0")
            await core.tg_answer_callback(qid, "已恢复默认目录" if ok else "保存失败")
            await _render_dir_browser(chat_id, user_id, message_id, token)
            return

    if action == "pick":
        guard_key = "115dir:%s:%s:%s" % (chat_id, message_id, action)
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=15.0) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            # pick current cid
            stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
            cid = int((stack[-1] or {}).get("cid") or 0)
            # save human-readable path for UI
            path_txt = " / ".join(
                [
                    str((x or {}).get("name") or "").strip()
                    for x in (stack or [])
                    if str((x or {}).get("name") or "").strip()
                ]
            )
            ok = await core.persist_cloud115_dir_async(str(cid), dir_name=path_txt)
            await core.tg_answer_callback(qid, "已保存" if ok else "保存失败")
            await _render_dir_browser(chat_id, user_id, message_id, token)
            return

    if action == "up":
        guard_key = "115dir:%s:%s:%s" % (chat_id, message_id, action)
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=2.0) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
            if len(stack) > 1:
                stack.pop()
                meta["stack"] = stack
                meta["offset"] = 0
            await _render_dir_browser(chat_id, user_id, message_id, token)
            return

    if action in ("next", "prev"):
        guard_key = "115dir:%s:%s:%s" % (chat_id, message_id, action)
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=2.0) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            off = int(meta.get("offset") or 0)
            page = int(meta.get("page") or 20)
            if action == "next":
                off += page
            else:
                off = max(0, off - page)
            meta["offset"] = off
            await _render_dir_browser(chat_id, user_id, message_id, token)
        return

    if action == "open":
        guard_key = "115dir:%s:%s:%s" % (chat_id, message_id, action)
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=2.0) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            # remain includes token:cid
            parts = remain.split(":")
            if len(parts) < 2:
                await core.tg_answer_callback(qid, "无效目录")
                return
            cid = int(parts[1] or 0)
            name_map = meta.get("name_map") or {}
            name = str(name_map.get(str(cid)) or "").strip() or str(cid)
            stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
            stack.append({"cid": cid, "name": name})
            meta["stack"] = stack
            meta["offset"] = 0
            await _render_dir_browser(chat_id, user_id, message_id, token)
            return

    await core.tg_answer_callback(qid, "未知操作")
