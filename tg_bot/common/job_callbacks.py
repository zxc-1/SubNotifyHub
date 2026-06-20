from __future__ import annotations

from importlib import import_module
from typing import Any, Dict

from core.logging import get_biz_logger
from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb
from tg_bot.storage.tables import jobs as jobs_tbl

biz = get_biz_logger(__name__)


def _job_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.JOB)


def __getattr__(name: str):
    if name == "JOB_PREFIX":
        return _job_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"JOB_PREFIX"})


async def on_job_callback(cb: Dict[str, Any]) -> None:
    """Handle job-related callbacks (called by dispatcher_callback router).

    Supported:
      job:cancel:<job_id>
    """
    data = str((cb or {}).get("data") or "")
    prefix = _job_prefix()
    if not data.startswith(prefix):
        return

    cb_id = str((cb or {}).get("id") or "")
    actor_id = int(((cb or {}).get("from") or {}).get("id") or 0)
    msg = (cb or {}).get("message") or {}
    chat_id = int(((msg.get("chat") or {}).get("id")) or 0)
    message_id = int(msg.get("message_id") or 0)

    rest = data[len(prefix) :]
    parts = rest.split(":")
    action = parts[0] if parts else ""
    job_id = parts[1] if len(parts) > 1 else ""

    if action == "cancel" and job_id:
        try:
            job = jobs_tbl.get_job(job_id)
        except Exception as e:
            biz.warn_once("任务读取失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            try:
                await tg_answer_callback(cb_id, "取消失败，请稍后重试")
            except Exception as answer_exc:
                biz.warn_once("⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=answer_exc)
                pass
            return

        if not _can_cancel_job(job, chat_id=chat_id, actor_id=actor_id):
            try:
                await tg_answer_callback(cb_id, "无权取消该任务")
            except Exception as e:
                biz.warn_once("⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                pass
            return

        try:
            jobs_tbl.request_cancel(job_id)
        except Exception as e:
            biz.warn_once("任务取消写入失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            try:
                await tg_answer_callback(cb_id, "取消失败，请稍后重试")
            except Exception as answer_exc:
                biz.warn_once("⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=answer_exc)
                pass
            return

        try:
            await tg_answer_callback(cb_id, "已请求取消，稍后生效")
        except Exception as e:
            biz.warn_once("⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            pass

        # Best-effort: clear keyboard to avoid repeated clicks
        try:
            current_text = str(msg.get("text") or "")
            if current_text:
                current_text += "\n\n⏳ 取消请求已提交…"
            else:
                current_text = "⏳ 取消请求已提交…"
            await tg_edit_message_kb(chat_id, message_id, current_text, reply_markup={"inline_keyboard": []})
        except Exception as e:
            biz.warn_once("⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            pass
        return

    try:
        await tg_answer_callback(cb_id, "未知操作")
    except Exception as e:
        biz.warn_once("⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        pass


def _can_cancel_job(job: Dict[str, Any] | None, *, chat_id: int, actor_id: int) -> bool:
    if not isinstance(job, dict):
        return False
    job_chat_id = int(job.get("chat_id") or 0)
    if job_chat_id and chat_id != job_chat_id:
        return False
    job_user_id = int(job.get("user_id") or 0)
    if job_user_id and actor_id != job_user_id:
        return False
    return True
