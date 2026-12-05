"""Default reasons for job error codes, and the {code, message} a job view shows."""

from services.media_workflows.stores.events import clean_event_text

# 任务引擎自己记的错误码给人看的说明；处理程序可以自己传说明
ERROR_DEFAULTS = {
    "TASK_TIMEOUT": "任务执行超过了时间上限",
    "OPERATION_OUTCOME_UNKNOWN": "已发出的操作结果不明，需要核对",
    "JOB_HANDLER_UNAVAILABLE": "这类任务没有可用的处理程序",
    "JOB_HANDLER_FAILED": "任务处理程序出错",
}
# 失败、部分完成却没记下错误码的任务（处理程序只回了状态），任务中心照样要能写出原因
_UNRECORDED_ERRORS = {
    "failed": ("JOB_FAILED", "任务失败，没有记录具体原因"),
    "partial_success": ("JOB_PARTIAL_SUCCESS", "任务部分完成，没有记录具体原因"),
}
_UNRECORDED_CODES = frozenset(code for code, _ in _UNRECORDED_ERRORS.values())


def public_error(state: str, code: str | None, message: str | None) -> dict | None:
    """The {code, message} a job shows; failed and partially successful jobs always carry one."""
    if code:
        return {"code": code, "message": clean_event_text(message or code)}
    if unrecorded := _UNRECORDED_ERRORS.get(state):
        return {"code": unrecorded[0], "message": unrecorded[1]}
    return None


def recorded_error_code(job: dict) -> str | None:
    """The error code a job view carries because the job recorded it; None when it only shows the no-reason placeholder.

    A parent that takes its own code from a child's outcome reads this, so its own fallback still covers
    children that recorded no reason.
    """
    code = (job.get("error") or {}).get("code")
    return None if code in _UNRECORDED_CODES else code
