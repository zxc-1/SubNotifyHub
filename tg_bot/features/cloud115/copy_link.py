"""Cloud115 'copy link' callbacks.

Refactored out of `tg_bot/cloud115_flow_part2.py`.
"""

from __future__ import annotations

from typing import Any, Dict

from core.logging import get_biz_logger
from tg_bot.common.session_manager import SESSION_MANAGER

from . import service as core

biz = get_biz_logger(__name__)


async def _process_115copy_callback(cb: Dict[str, Any]) -> None:
    """Handle '复制链接' callback for offline receipt cards."""
    qid = str(cb.get("id") or "")
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    chat_id = int(chat.get("id") or 0)
    message_id = int(msg.get("message_id") or 0)
    from_u = cb.get("from") or {}
    user_id = int(from_u.get("id") or 0)

    data = str(cb.get("data") or "")
    if not data.startswith(core._COPY_CB_PREFIX):
        return
    key = data[len(core._COPY_CB_PREFIX) :].strip()
    if not key:
        await core.tg_answer_callback(qid, "无效")
        return

    row = await SESSION_MANAGER.require_callback(
        "115copy",
        key,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        qid=qid,
        answer_cb=core.tg_answer_callback,
        clear_keyboard=core.tg_clear_keyboard,
        expire_text="已过期",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=False,  # fixed TTL
    )
    if not row:
        return

    url = str((row or {}).get("url") or "").strip()
    if not url:
        await core.tg_answer_callback(qid, "无效")
        return

    await core.tg_answer_callback(qid, "已发送")
    try:
        await core.tg_send_message(chat_id, f"🔗 复制链接：\n{url}")
    except Exception:
        biz.detail("异常已抑制", exc_info=True)
