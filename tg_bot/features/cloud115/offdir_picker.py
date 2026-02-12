from __future__ import annotations

"""Cloud115 one-shot directory picker for each offline submission.

Refactored out of `tg_bot/cloud115_flow_part2.py` and
`tg_bot/cloud115_flow_part3.py`.

IMPORTANT: Keep callback_data formats, session scopes, and TTL behavior unchanged.
"""
from core.logging import get_biz_logger
biz = get_biz_logger(__name__)


from typing import Any, Dict, List, Optional

from . import service as core
from tg_bot.common.callback_guard import CALLBACK_GUARD
from tg_bot.common.session_manager import SESSION_MANAGER


async def start_offdir_picker(
    chat_id: int,
    user_id: int,
    urls: List[str],
    *,
    edit_message_id: Optional[int] = None,
) -> None:
    """Ask user to pick a directory for THIS submission (does not change global default).

    When `edit_message_id` is provided, the directory browser will edit that message
    instead of sending a new message. This enables an instant "processing" reply
    (like the share-link flow) before we do network I/O to 115.
    """
    try:
        SESSION_MANAGER.cleanup()
    except (RuntimeError, AttributeError) as e:
        biz.detail("会话管理器清理失败（已忽略）", reason=type(e).__name__)

    token = SESSION_MANAGER.create(
        core._OFFDIR_SCOPE,
        chat_id=int(chat_id),
        user_id=int(user_id),
        message_id=int(edit_message_id or 0),
        data={
            "urls": list(urls or []),
            "stack": [{"cid": 0, "name": "根目录"}],
            "name_map": {},
            "offset": 0,
            "page": 20,
        },
        ttl_sec=int(core._OFFDIR_SESSION_TTL_SEC),
        sliding=True,
    )
    await _render_offdir_browser(chat_id, user_id, edit_message_id=edit_message_id, token=token)


async def _render_offdir_browser(chat_id: int, user_id: int, *, edit_message_id: Optional[int], token: str) -> None:
    s = core.get_settings()
    cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
    if not cookie:
        txt = "❌ 未配置 CLOUD115_COOKIE，请先 /lixian → 115 扫码登录"
        if edit_message_id:
            try:
                await core.tg_clear_keyboard(chat_id, int(edit_message_id))
            except (RuntimeError, OSError) as e:
                biz.detail("清除键盘失败（已忽略）", message_id=edit_message_id, reason=type(e).__name__)
            await core.tg_edit_message_kb(chat_id, int(edit_message_id), txt, reply_markup={"inline_keyboard": []})
        else:
            await core.tg_send_message(chat_id, txt)
        return

    it_s = SESSION_MANAGER.get_item(core._OFFDIR_SCOPE, token, touch=True)
    if not it_s:
        txt = "⏱️ 会话已过期，请重新提交"
        if edit_message_id:
            try:
                await core.tg_clear_keyboard(chat_id, int(edit_message_id))
            except (RuntimeError, OSError) as e:
                biz.detail("清除键盘失败（已忽略）", message_id=edit_message_id, reason=type(e).__name__)
            try:
                await core.tg_edit_message_kb(chat_id, int(edit_message_id), txt, reply_markup={"inline_keyboard": []})
            except (RuntimeError, OSError) as e:
                biz.detail("编辑消息失败（已忽略）", message_id=edit_message_id, reason=type(e).__name__)
        else:
            await core.tg_send_message(chat_id, txt)
        return

    meta = it_s.data or {}
    urls = meta.get("urls") or []
    stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
    cur_cid = int((stack[-1] or {}).get("cid") or 0)
    offset = int(meta.get("offset") or 0)
    page = int(meta.get("page") or 20)

    timeout = float(getattr(s, 'CLOUD115_API_TIMEOUT_SEC', 30.0) or 30.0)
    cl = core.Cloud115Client(cookie, timeout=timeout)
    try:
        folders, total = await cl.list_child_folders(cur_cid, offset=offset, limit=page)
    except Exception as e:
        txt = f"❌ 获取目录失败：{e}"
        if edit_message_id:
            await core.tg_edit_message_kb(chat_id, int(edit_message_id), txt)
        else:
            await core.tg_send_message(chat_id, txt)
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

    path_txt = " / ".join(
        [
            str((x or {}).get("name") or "").strip()
            for x in (stack or [])
            if str((x or {}).get("name") or "").strip()
        ]
    ) or "根目录"

    head = (
        "📂 请选择本次离线任务保存目录\n"
        f"🔗 本次：{len(urls)} 条\n"
        f"📍 当前：{path_txt}｜第 {offset // page + 1} 页\n\n"
        "点击文件夹进入；点“✅ 选当前目录(本次)”立即提交。"
    )

    rows: List[List[Dict[str, str]]] = []
    rows.append(
        [
            {"text": "✅ 选当前目录(本次)", "callback_data": f"{core._OFFDIR_CB_PREFIX}pick:{token}"},
            {"text": "⚙️ 使用默认目录", "callback_data": f"{core._OFFDIR_CB_PREFIX}default:{token}"},
        ]
    )
    rows.append([
        {"text": "❌ 取消", "callback_data": f"{core._OFFDIR_CB_PREFIX}cancel:{token}"},
    ])

    nav_row: List[Dict[str, str]] = []
    if len(stack) > 1:
        nav_row.append({"text": "⬅️ 上一级", "callback_data": f"{core._OFFDIR_CB_PREFIX}up:{token}"})
    if cur_cid != 0:
        nav_row.append({"text": "🏠 根目录", "callback_data": f"{core._OFFDIR_CB_PREFIX}root:{token}"})
    if offset > 0:
        nav_row.append({"text": "⬅️ 上一页", "callback_data": f"{core._OFFDIR_CB_PREFIX}prev:{token}"})
    if int(total or 0) > (offset + page):
        nav_row.append({"text": "➡️ 下一页", "callback_data": f"{core._OFFDIR_CB_PREFIX}next:{token}"})
    if nav_row:
        rows.append(nav_row)

    for it in folders[:page]:
        name = str(getattr(it, "name", "") or "").strip() or str(getattr(it, "file_id", "") or "")
        cid = int(getattr(it, "file_id", 0) or 0)
        if cid <= 0:
            continue
        rows.append([
            {"text": ("📁 " + name)[:64], "callback_data": f"{core._OFFDIR_CB_PREFIX}open:{token}:{cid}"}
        ])

    if edit_message_id:
        await core.tg_edit_message_kb(chat_id, int(edit_message_id), head, reply_markup={"inline_keyboard": rows})
    else:
        await core.tg_send_message(chat_id, head, reply_markup={"inline_keyboard": rows})


async def _process_115offdir_callback(cb: Dict[str, Any]) -> None:
    qid = cb.get("id")
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    chat_id = int(chat.get("id") or 0)
    message_id = int(msg.get("message_id") or 0)
    from_u = cb.get("from") or {}
    user_id = int(from_u.get("id") or 0)

    data = str(cb.get("data") or "")
    if not data.startswith(core._OFFDIR_CB_PREFIX):
        return
    parts = data[len(core._OFFDIR_CB_PREFIX) :].split(":")
    act = parts[0] if parts else ""
    token = parts[1] if len(parts) >= 2 else ""

    meta = await SESSION_MANAGER.require_callback(
        core._OFFDIR_SCOPE,
        token,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        qid=str(qid or ""),
        answer_cb=core.tg_answer_callback,
        clear_keyboard=core.tg_clear_keyboard,
        expire_text="已过期",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
    )
    if not meta:
        return

    # NOTE: Users may click inline buttons repeatedly and Telegram can deliver
    # callbacks concurrently. For navigation actions, this can corrupt the
    # in-session state (e.g. stack appended twice, offset jumped twice) and lead
    # to choosing the wrong directory.
    #
    # We keep the guard TTL short to only suppress rapid repeats.
    nav_guard_key = f"115offdir_nav:{chat_id}:{message_id}:{act}"

    if act == "cancel":
        SESSION_MANAGER.pop(core._OFFDIR_SCOPE, token)
        await core.tg_answer_callback(qid, "已取消")
        try:
            await core.tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, OSError) as e:
            biz.detail("清除键盘失败（已忽略）", message_id=message_id, reason=type(e).__name__)
        await core.tg_edit_message_kb(chat_id, message_id, "❌ 已取消本次离线提交", reply_markup={"inline_keyboard": []})
        return

    if act == "default":
        guard_key = f"115offdir:{chat_id}:{message_id}:default"
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=300.0) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            urls = meta.get("urls") or []
            SESSION_MANAGER.pop(core._OFFDIR_SCOPE, token)
            await core.tg_answer_callback(qid, "使用默认目录")
        try:
            await core.tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, OSError) as e:
            biz.detail("清除键盘失败（已忽略）", message_id=message_id, reason=type(e).__name__)
        await core.tg_edit_message_kb(chat_id, message_id, "📥 已选择默认目录，正在提交…", reply_markup={"inline_keyboard": []})
        msgs = await core.handle_cloud115_offline(chat_id, urls, wp_path_id_override=None, user_id=user_id)
        for m in msgs:
            await core.tg_send_message_ret(chat_id, m.text, reply_markup=m.reply_markup)
        return

    if act == "pick":
        guard_key = f"115offdir:{chat_id}:{message_id}:pick"
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=300.0) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            urls = meta.get("urls") or []
            stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
            cur_cid = int((stack[-1] or {}).get("cid") or 0)
            path_txt = " / ".join(
                [
                    str((x or {}).get("name") or "").strip()
                    for x in (stack or [])
                    if str((x or {}).get("name") or "").strip()
                ]
            ) or "根目录"
            SESSION_MANAGER.pop(core._OFFDIR_SCOPE, token)
            await core.tg_answer_callback(qid, "已选择目录")
        try:
            await core.tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, OSError) as e:
            biz.detail("清除键盘失败（已忽略）", message_id=message_id, reason=type(e).__name__)
        await core.tg_edit_message_kb(
            chat_id,
            message_id,
            f"📥 已选择目录：{path_txt} (cid={cur_cid})，正在提交…",
            reply_markup={"inline_keyboard": []},
        )
        wp = cur_cid if cur_cid > 0 else None
        msgs = await core.handle_cloud115_offline(chat_id, urls, wp_path_id_override=wp, user_id=user_id)
        for m in msgs:
            await core.tg_send_message_ret(chat_id, m.text, reply_markup=m.reply_markup)
        return

    # navigation/open (meta is a live dict reference inside SessionManager)
    if act in ("next", "prev"):
        async with CALLBACK_GUARD.guard(nav_guard_key, ttl_sec=1.8) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            page = int(meta.get("page") or 20)
            offset = int(meta.get("offset") or 0)
            meta["offset"] = offset + page if act == "next" else max(0, offset - page)
            await core.tg_answer_callback(qid, "翻页")
            await _render_offdir_browser(chat_id, user_id, edit_message_id=message_id, token=token)
            return

    if act == "up":
        async with CALLBACK_GUARD.guard(nav_guard_key, ttl_sec=1.8) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
            if len(stack) > 1:
                stack.pop()
                meta["stack"] = stack
            meta["offset"] = 0
            await core.tg_answer_callback(qid, "上一级")
            await _render_offdir_browser(chat_id, user_id, edit_message_id=message_id, token=token)
            return

    if act == "root":
        async with CALLBACK_GUARD.guard(nav_guard_key, ttl_sec=1.8) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            meta["stack"] = [{"cid": 0, "name": "根目录"}]
            meta["offset"] = 0
            await core.tg_answer_callback(qid, "根目录")
            await _render_offdir_browser(chat_id, user_id, edit_message_id=message_id, token=token)
            return

    if act == "open":
        async with CALLBACK_GUARD.guard(nav_guard_key, ttl_sec=1.8) as ok:
            if not ok:
                await core.tg_answer_callback(qid, "处理中，请勿重复点击")
                return
            if len(parts) < 3:
                await core.tg_answer_callback(qid, "无效目录")
                return
            cid = int(parts[2] or 0)
            name_map = meta.get("name_map") or {}
            name = str(name_map.get(str(cid)) or "").strip() or str(cid)
            stack = meta.get("stack") or [{"cid": 0, "name": "根目录"}]
            stack.append({"cid": cid, "name": name})
            meta["stack"] = stack
            meta["offset"] = 0
            await core.tg_answer_callback(qid, "打开")
            await _render_offdir_browser(chat_id, user_id, edit_message_id=message_id, token=token)
            return

    await core.tg_answer_callback(qid, "未知操作")
