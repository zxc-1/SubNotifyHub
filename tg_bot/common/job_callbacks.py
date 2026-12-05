from __future__ import annotations

from importlib import import_module
from typing import Any, Dict

from core.logging import get_biz_logger
from ports.tg_bot_api import tg_answer_callback, tg_clear_keyboard
from tg_bot.storage.tables import jobs as jobs_tbl

biz = get_biz_logger(__name__)

_WARN_GENERIC = "⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。"
_WARN_READ_FAILED = "任务读取失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。"
_WARN_WRITE_FAILED = "任务取消写入失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。"

# 取消只在任务开始前检查：已经开始的一定会做完（离线提交到 115 撤不回），提示不能说成「稍后生效」
CANCEL_REQUESTED_TEXT = "已请求取消：还没开始的不再执行；已经在执行的会做完，结束后会说明"
_FINISHED_STATUSES = frozenset({"done", "failed", "cancelled"})


def _job_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.JOB)


def __getattr__(name: str):
    if name == "JOB_PREFIX":
        return _job_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"JOB_PREFIX"})


async def _answer_best_effort(cb_id: str, text: str, *, key: str) -> None:
    """Best-effort callback answer; failure is logged with a unique key, never raised."""
    try:
        await tg_answer_callback(cb_id, text)
    except Exception as e:
        biz.warn_once(_WARN_GENERIC, key=key, exc=e)


async def _clear_cancel_keyboard(chat_id: int, message_id: int) -> None:
    """只收起取消按钮，正文不动：点按钮时任务可能已经把这条消息改成最终回执，拿回调里的旧正文回写会把回执盖掉。"""
    try:
        await tg_clear_keyboard(chat_id, message_id)
    except Exception as e:
        biz.warn_once(_WARN_GENERIC, key="job_callbacks:clear_keyboard_failed", exc=e)


async def _handle_cancel_job(*, cb_id: str, job_id: str, chat_id: int, actor_id: int, message_id: int) -> None:
    """Handle the job:cancel:<job_id> action with fail-closed ownership check."""
    try:
        job = jobs_tbl.get_job(job_id)
    except Exception as e:
        biz.warn_once(_WARN_READ_FAILED, key="job_callbacks:get_job_failed", exc=e)
        await _answer_best_effort(cb_id, "取消失败，请稍后重试", key="job_callbacks:answer_cancel_failed_after_get_job")
        return

    if not _can_cancel_job(job, chat_id=chat_id, actor_id=actor_id):
        await _answer_best_effort(cb_id, "无权取消该任务", key="job_callbacks:answer_no_auth_failed")
        return

    if str((job or {}).get("status") or "") in _FINISHED_STATUSES:
        # 任务已经结束：不写取消标记，也不动这条消息（它的按钮可能是最终回执自带的）
        await _answer_best_effort(cb_id, "任务已结束，无需取消", key="job_callbacks:answer_finished_failed")
        return

    try:
        jobs_tbl.request_cancel(job_id)
    except Exception as e:
        biz.warn_once(_WARN_WRITE_FAILED, key="job_callbacks:request_cancel_failed", exc=e)
        await _answer_best_effort(cb_id, "取消失败，请稍后重试", key="job_callbacks:answer_cancel_failed_after_request")
        return

    await _answer_best_effort(cb_id, CANCEL_REQUESTED_TEXT, key="job_callbacks:answer_cancel_ok_failed")
    if _finished_meanwhile(job_id):
        # 读任务到现在这段时间里任务已经结束：这条消息已经是最终回执，键盘是回执自带的（比如「复制链接」），不清
        return
    await _clear_cancel_keyboard(chat_id, message_id)


def _finished_meanwhile(job_id: str) -> bool:
    try:
        job = jobs_tbl.get_job(job_id)
    except Exception as e:
        # 再读失败按还没结束处理：照旧收起取消按钮
        biz.warn_once(_WARN_READ_FAILED, key="job_callbacks:recheck_job_failed", exc=e)
        return False
    return str((job or {}).get("status") or "") in _FINISHED_STATUSES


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
        await _handle_cancel_job(cb_id=cb_id, job_id=job_id, chat_id=chat_id, actor_id=actor_id, message_id=message_id)
        return

    await _answer_best_effort(cb_id, "未知操作", key="job_callbacks:answer_unknown_failed")


def _can_cancel_job(job: Dict[str, Any] | None, *, chat_id: int, actor_id: int) -> bool:
    if not isinstance(job, dict):
        return False
    job_chat_id = int(job.get("chat_id") or 0)
    job_user_id = int(job.get("user_id") or 0)
    # fail-closed（P0）：owner 未知（chat_id/user_id 缺失或为 0）一律拒绝，避免群聊中
    # 任一授权用户取消他人/历史任务。任务持久化时必须写全 owner。
    if job_chat_id <= 0 or job_user_id <= 0:
        return False
    return chat_id == job_chat_id and actor_id == job_user_id
