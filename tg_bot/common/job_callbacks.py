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


async def _answer_best_effort(cb_id: str, text: str) -> None:
    try:
        await tg_answer_callback(cb_id, text)
    except Exception as e:
        biz.warn_once("⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


async def _clear_cancel_keyboard(chat_id: int, message_id: int, msg: Dict[str, Any]) -> None:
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


async def _handle_cancel_job(*, cb_id: str, job_id: str, chat_id: int, actor_id: int, message_id: int, msg: Dict[str, Any]) -> None:
    try:
        job = jobs_tbl.get_job(job_id)
    except Exception as e:
        biz.warn_once("任务读取失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        await _answer_best_effort(cb_id, "取消失败，请稍后重试")
        return

    if not _can_cancel_job(job, chat_id=chat_id, actor_id=actor_id):
        await _answer_best_effort(cb_id, "无权取消该任务")
        return

    try:
        jobs_tbl.request_cancel(job_id)
    except Exception as e:
        biz.warn_once("任务取消写入失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        await _answer_best_effort(cb_id, "取消失败，请稍后重试")
        return

    await _answer_best_effort(cb_id, "已请求取消，稍后生效")
    await _clear_cancel_keyboard(chat_id, message_id, msg)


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
        await _handle_cancel_job(cb_id=cb_id, job_id=job_id, chat_id=chat_id, actor_id=actor_id, message_id=message_id, msg=msg)
        return

    await _answer_best_effort(cb_id, "未知操作")


def _can_cancel_job(job: Dict[str, Any] | None, *, chat_id: int, actor_id: int) -> bool:
    if not isinstance(job, dict):
        return False
    job_chat_id = int(job.get("chat_id") or 0)
    job_user_id = int(job.get("user_id") or 0)
    # fail-closed：owner 未知（chat_id/user_id 缺失或为 0）一律拒绝，避免群聊中
    # 任一授权用户取消他人/历史任务。任务持久化时必须写全 owner。
    if job_chat_id <= 0 or job_user_id <= 0:
        return False
    return chat_id == job_chat_id and actor_id == job_user_id
