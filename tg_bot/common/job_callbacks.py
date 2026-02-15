from __future__ import annotations

from typing import Any, Dict

from core.logging import get_biz_logger
from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb
from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.storage.tables import jobs as jobs_tbl

biz = get_biz_logger(__name__)

JOB_PREFIX = CBPrefix.JOB  # 'job:'


async def on_job_callback(cb: Dict[str, Any]) -> None:
    """Handle job-related callbacks (called by dispatcher_callback router).

    Supported:
      job:cancel:<job_id>
    """
    data = str((cb or {}).get("data") or "")
    if not data.startswith(str(JOB_PREFIX)):
        return

    cb_id = str((cb or {}).get("id") or "")
    msg = (cb or {}).get("message") or {}
    chat_id = int(((msg.get("chat") or {}).get("id")) or 0)
    message_id = int(msg.get("message_id") or 0)

    rest = data[len(str(JOB_PREFIX)) :]
    parts = rest.split(":")
    action = parts[0] if parts else ""
    job_id = parts[1] if len(parts) > 1 else ""

    if action == "cancel" and job_id:
        try:
            jobs_tbl.request_cancel(job_id)
        except Exception:
            biz.detail("任务取消写入失败", exc_info=True)

        try:
            await tg_answer_callback(cb_id, "已请求取消，稍后生效")
        except Exception:
            biz.detail("⚠️ 操作异常", exc_info=True)
            pass

        # Best-effort: clear keyboard to avoid repeated clicks
        try:
            current_text = str(msg.get("text") or "")
            if current_text:
                current_text += "\n\n⏳ 取消请求已提交…"
            else:
                current_text = "⏳ 取消请求已提交…"
            await tg_edit_message_kb(chat_id, message_id, current_text, reply_markup={"inline_keyboard": []})
        except Exception:
            biz.detail("⚠️ 操作异常", exc_info=True)
            pass
        return

    try:
        await tg_answer_callback(cb_id, "未知操作")
    except Exception:
        biz.detail("⚠️ 操作异常", exc_info=True)
        pass
