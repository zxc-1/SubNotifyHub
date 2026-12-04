"""Cloud115 'copy link' callbacks.

Refactored out of `tg_bot/cloud115_flow_part2.py`.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict

from core.logging import get_biz_logger
from tg_bot.common.session_manager import SESSION_MANAGER

biz = get_biz_logger(__name__)


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _tg_bot_api_module():
    return import_module("ports.tg_bot_api")


def _copy_cb_prefix() -> str:
    return str(_prefixes_module().CBPrefix.C115_COPY)


async def _process_115copy_callback(cb: Dict[str, Any]) -> None:
    """Handle '复制链接' callback for offline receipt cards."""
    tg_api = _tg_bot_api_module()
    qid = str(cb.get("id") or "")
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    chat_id = int(chat.get("id") or 0)
    message_id = int(msg.get("message_id") or 0)
    from_u = cb.get("from") or {}
    user_id = int(from_u.get("id") or 0)

    data = str(cb.get("data") or "")
    copy_cb_prefix = _copy_cb_prefix()
    if not data.startswith(copy_cb_prefix):
        return
    key = data[len(copy_cb_prefix) :].strip()
    if not key:
        await tg_api.tg_answer_callback(qid, "无效")
        return

    row = await SESSION_MANAGER.require_callback(
        "115copy",
        key,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        qid=qid,
        answer_cb=tg_api.tg_answer_callback,
        clear_keyboard=tg_api.tg_clear_keyboard,
        # 过期只弹窗、不清键盘：这个键盘有时还带着没过期的按钮（重复确认的「跳过 / 仍然提交」），链接本身就在正文里
        expire_text="复制按钮已过期：链接就在这条消息里，长按正文复制",
        forbid_text="无权限",
        clear_on_expire=False,
        show_alert=True,
        touch=False,  # fixed TTL
    )
    if not row:
        return

    url = str((row or {}).get("url") or "").strip()
    if not url:
        await tg_api.tg_answer_callback(qid, "无效")
        return

    await tg_api.tg_answer_callback(qid, "已发送")
    try:
        await tg_api.tg_send_message(chat_id, f"🔗 复制链接：\n{url}")
    except Exception:
        biz.warn_once("⚠️ 非关键异常已忽略：异常已抑制。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
