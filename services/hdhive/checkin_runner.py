from __future__ import annotations

import threading
import time
from typing import Any, Callable, TypeVar

_T = TypeVar("_T")

# 手动签到（全部 / 单账号）和定时签到共用这把锁：一轮要逐个账号登录，可能跑好几分钟，
# 两轮同时跑会让同一个账号并发登录、重复发通知。部署只有单进程（APP_ROLE=all），进程内的锁就够。
# 只在执行签到的线程里获取和释放：协程被取消时线程还会接着跑，锁不能跟着协程提前释放。
_checkin_lock = threading.Lock()
# 谁拿着锁：接口拒绝手动签到时据此说清是在等定时签到还是另一次手动签到。只在持锁期间有值。
HOLDER_MANUAL = "manual"
HOLDER_SCHEDULED = "scheduled"
_holder = ""


class CheckinBusyError(RuntimeError):
    """另一轮签到正在进行。"""


def checkin_lock_held() -> bool:
    return _checkin_lock.locked()


def checkin_lock_holder() -> str:
    """持锁方（HOLDER_MANUAL / HOLDER_SCHEDULED）；没人持锁或持锁方没说明时是空串。"""
    return _holder if _checkin_lock.locked() else ""


def run_checkin_exclusive(fn: Callable[[], _T], *, wait: bool, on_wait: Callable[[], None] | None = None, holder: str = "") -> _T:
    """持有签到锁执行 fn。wait=False 时锁被占用就抛 CheckinBusyError；wait=True 时等上一轮结束，先调 on_wait。"""

    global _holder
    if not _checkin_lock.acquire(blocking=False):
        if not wait:
            raise CheckinBusyError("另一轮签到正在进行")
        if on_wait is not None:
            on_wait()
        _checkin_lock.acquire()
    _holder = holder
    try:
        return fn()
    finally:
        _holder = ""
        _checkin_lock.release()


def _success_result_message(results: list[dict[str, Any]]) -> str:
    if not results or not all(r.get("ok") is True for r in results):
        return ""
    if any(str(r.get("kind") or "") == "already" for r in results):
        return "完成（含跳过）"
    return "完成"


def checkin_all_accounts(on_result: Callable[[list[dict[str, Any]], int], None] | None = None) -> list[dict[str, Any]]:
    """逐个账号签到。on_result(已签完的结果快照, 账号总数) 在开始时调一次，之后每签完一个账号调一次。"""
    from tg_bot.features.hdhive import checkin as feature_checkin

    accounts = feature_checkin._parse_accounts_from_settings()
    if not accounts:
        feature_checkin.biz.fail(
            "❌ HDHive 自动签到失败：未配置任何可用账号，无法执行。建议：在管理后台「账号管理」新增账号并保存（HDHIVE_ACCOUNTS）。",
            配置项="HDHIVE_ACCOUNTS",
        )
        return [
            {
                "ok": False,
                "kind": "failed",
                "message": "no_accounts_configured",
                "description": "HDHIVE_ACCOUNTS 为空或无有效账号（需要 username+password）",
                "username": "系统",
                "remark": "系统",
            }
        ]

    results: list[dict[str, Any]] = []
    if on_result is not None:
        on_result([], len(accounts))
    for idx, acc in enumerate(accounts):
        if idx:
            time.sleep(1.2)

        with feature_checkin.biz.entry(domain="HDHive", action="自动签到", 用户=acc.username):
            try:
                result = feature_checkin.checkin_account(username=acc.username, password=acc.password)
            except Exception as exc:
                feature_checkin.biz.fail(
                    "❌ HDHive 签到异常：已记录，将继续处理下一个账号。建议：查看堆栈并检查网络/站点状态；如持续失败可临时禁用该账号。",
                    exc=exc,
                )
                result = {"ok": False, "kind": "failed", "message": type(exc).__name__}
            result_msg = _success_result_message([result])
            if result_msg:
                feature_checkin.biz.set_result("ok", result_msg)

        try:
            ts = feature_checkin._record_last_checkin(acc.username, result)
            if ts:
                result["ts"] = ts
        except Exception as exc:
            feature_checkin.biz.warn(
                "⚠️ 写入签到结果缓存失败：不影响本次签到，但后台页面可能无法展示上次签到状态。建议：检查 KV 存储/权限；如需展示请修复后重试。",
                用户=acc.username,
                错误类型=type(exc).__name__,
                exc=exc,
            )

        result["username"] = acc.username
        result["remark"] = acc.remark
        results.append(result)
        if on_result is not None:
            on_result(list(results), len(accounts))

    return results
