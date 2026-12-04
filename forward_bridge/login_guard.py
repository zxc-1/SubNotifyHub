"""Forward / Rex 测试登录的失败限流与失败通知限频（进程内，单容器部署够用）。

同一来源 IP 在 WINDOW_SEC 内失败 MAX_FAILURES 次后，后续登录直接 429，不再请求 MediaHelp；
最早一次失败移出窗口后自动解锁，登录成功清零（计数规则在 core.login_rate_limit，和管理后台登录共用，
但各用各的实例）。失败通知全局 NOTIFY_INTERVAL_SEC 内只发一条，期间被合并的次数随下一条通知带出；
限频期结束时还有没带出去的，补发一条汇总。
"""

from __future__ import annotations

import asyncio
import contextvars
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import JSONResponse

from core.logging import get_biz_logger
from core.login_rate_limit import MAX_FAILURES, WINDOW_SEC, LoginRateLimiter
from core.task_registry import create_task_logged
from core.webhook_security import get_remote_ip

from .presenters import build_forward_response

biz = get_biz_logger(__name__)

NOTIFY_INTERVAL_SEC = 600.0

# (delay 秒, 到点要跑的协程函数) -> 是否排上了
Scheduler = Callable[[float, Callable[[], Awaitable[None]]], bool]
# (被合并的失败次数, 最后一次被合并的失败的通知来源) -> 发汇总通知
SummarySender = Callable[[int, dict], Awaitable[None]]


def schedule_on_running_loop(delay: float, callback: Callable[[], Awaitable[None]]) -> bool:
    """默认定时器：挂到当前事件循环上；不在事件循环里（排不上）返回 False。

    到点时在空的 contextvars 上下文里起任务：不继承触发它的那次请求的日志分组和通知来源。
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        biz.warn("⚠️ 登录失败汇总通知未排上：当前不在事件循环里。被合并的次数会随下一条失败通知带出，无需操作。")
        return False

    def _fire() -> None:
        create_task_logged(callback(), name="MediaHelp 登录失败汇总通知", log=biz)

    loop.call_later(max(0.0, delay), _fire, context=contextvars.Context())
    return True


class LoginGuard(LoginRateLimiter):
    """失败限流（见 core.login_rate_limit）之外，再管「MediaHelp 登录失败」通知的全局限频。"""

    def __init__(self, clock: Callable[[], float] = time.monotonic, scheduler: Scheduler = schedule_on_running_loop) -> None:
        super().__init__(clock)
        self._scheduler = scheduler
        self._last_notify: float | None = None
        self._suppressed = 0
        self._summary_origin: dict = {}
        self._summary_scheduled = False

    def take_notify_slot(self, *, origin: dict | None = None, on_summary: SummarySender | None = None) -> int | None:
        """可以发失败通知时返回此前被合并的次数；还在限频期内返回 None 并计入合并次数。

        传了 on_summary 时，被合并的次数在限频期结束时用它补发一条汇总（期间又有失败抢到通知就不发，次数随那条带出）。
        """
        now = self._clock()
        if self._last_notify is not None and now - self._last_notify < NOTIFY_INTERVAL_SEC:
            self._suppressed += 1
            self._summary_origin = dict(origin or {})
            if on_summary is not None:
                self._schedule_summary(on_summary)
            return None
        self._last_notify = now
        suppressed, self._suppressed = self._suppressed, 0
        return suppressed

    def _schedule_summary(self, on_summary: SummarySender) -> None:
        if self._summary_scheduled or not self._suppressed or self._last_notify is None:
            return
        delay = max(0.0, self._last_notify + NOTIFY_INTERVAL_SEC - self._clock())

        async def _flush() -> None:
            self._summary_scheduled = False
            if self._last_notify is not None and self._clock() - self._last_notify < NOTIFY_INTERVAL_SEC:
                # 中途有失败抢到了通知、开了新的限频期：等到这一期结束再看
                self._schedule_summary(on_summary)
                return
            if not self._suppressed:
                return
            count, self._suppressed = self._suppressed, 0
            self._last_notify = self._clock()
            await on_summary(count, self._summary_origin)

        self._summary_scheduled = self._scheduler(delay, _flush)


_guard = LoginGuard()


def get_login_guard() -> LoginGuard:
    return _guard


def reset_login_guard(*, clock: Callable[[], float] | None = None, scheduler: Scheduler | None = None) -> LoginGuard:
    """换一个全新的限流器（测试用）；clock 为空时用 time.monotonic，scheduler 为空时挂到当前事件循环。"""
    global _guard
    _guard = LoginGuard(clock or time.monotonic, scheduler or schedule_on_running_loop)
    return _guard


def client_key(request: Request) -> str:
    return get_remote_ip(request)


def rate_limited_response(retry_after: int) -> JSONResponse:
    return JSONResponse(
        build_forward_response(False, "too many failed login attempts", code="LOGIN_RATE_LIMITED"),
        status_code=429,
        headers={"Retry-After": str(retry_after)},
    )


@dataclass(frozen=True)
class LoginAttempt:
    key: str
    # 放行时记下的那次失败；MediaHelp 连不上这类不怪用户的情况用它撤回（get_login_guard().release）
    stamp: float | None
    rejected: JSONResponse | None


def admit_login_attempt(request: Request) -> LoginAttempt:
    """放行前先记一次失败，成功后再清零。

    检查和占位之间没有 await，同一来源并发的请求最多只有 MAX_FAILURES 个能打到 MediaHelp。
    """
    key = client_key(request)
    guard = get_login_guard()
    retry = guard.retry_after(key)
    if retry:
        # 只改这一组的结论行（⚠️ 而不是 ✅ 完成），不再单独记一条：被锁期间每个请求都会走到这里。
        biz.set_result("warn", "已拒绝（失败次数过多，429，未请求 MediaHelp）", 来源IP=key, retry_after=retry)
        return LoginAttempt(key, None, rate_limited_response(retry))
    return LoginAttempt(key, guard.record_failure(key), None)


def warn_if_locked(key: str, *, client_name: str) -> None:
    retry = get_login_guard().retry_after(key)
    if not retry:
        return
    biz.warn(
        f"⚠️ {client_name} 测试登录已暂停：同一来源 IP {int(WINDOW_SEC // 60)} 分钟内失败 {MAX_FAILURES} 次，"
        f"之后 {retry} 秒内的登录都会返回 429，不再请求 MediaHelp。"
        "建议：确认是否有人在猜密码；如果服务在反向代理后面，在配置页 Webhook 面板打开「部署在反向代理后面」并填写「可信代理 IP」"
        "（WEBHOOK_TRUSTED_PROXY_IPS），否则所有请求都按代理的 IP 计数，一个人输错会锁住所有人。",
        来源IP=key,
        retry_after=retry,
    )
