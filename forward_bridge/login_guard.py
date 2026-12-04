"""Forward / Rex 测试登录的失败限流与失败通知限频（进程内，单容器部署够用）。

同一来源 IP 在 WINDOW_SEC 内失败 MAX_FAILURES 次后，后续登录直接 429，不再请求 MediaHelp；
最早一次失败移出窗口后自动解锁，登录成功清零。失败通知全局 NOTIFY_INTERVAL_SEC 内只发一条，
期间被合并的次数随下一条通知带出。
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable

from fastapi import Request
from fastapi.responses import JSONResponse

from core.logging import get_biz_logger
from core.webhook_security import get_remote_ip

from .presenters import build_forward_response

biz = get_biz_logger(__name__)

MAX_FAILURES = 5
WINDOW_SEC = 600.0
NOTIFY_INTERVAL_SEC = 600.0
_MAX_KEYS = 4096


class LoginGuard:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._failures: dict[str, deque[float]] = {}
        self._last_notify: float | None = None
        self._suppressed = 0

    def _recent(self, key: str, now: float) -> deque[float] | None:
        stamps = self._failures.get(key)
        if stamps is None:
            return None
        while stamps and stamps[0] <= now - WINDOW_SEC:
            stamps.popleft()
        if not stamps:
            del self._failures[key]
            return None
        return stamps

    def retry_after(self, key: str) -> int:
        """已锁定时返回还需等待的秒数（至少 1），未锁定返回 0。"""
        now = self._clock()
        stamps = self._recent(key, now)
        if stamps is None or len(stamps) < MAX_FAILURES:
            return 0
        return max(1, math.ceil(stamps[0] + WINDOW_SEC - now))

    def record_failure(self, key: str) -> None:
        now = self._clock()
        stamps = self._recent(key, now)
        if stamps is None:
            if len(self._failures) >= _MAX_KEYS:
                self._evict(now)
            stamps = self._failures[key] = deque(maxlen=MAX_FAILURES)
        stamps.append(now)

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)

    def take_notify_slot(self) -> int | None:
        """可以发失败通知时返回此前被合并的次数；还在限频期内返回 None 并计入合并次数。"""
        now = self._clock()
        if self._last_notify is not None and now - self._last_notify < NOTIFY_INTERVAL_SEC:
            self._suppressed += 1
            return None
        self._last_notify = now
        suppressed, self._suppressed = self._suppressed, 0
        return suppressed

    def _evict(self, now: float) -> None:
        for key in list(self._failures):
            self._recent(key, now)
        while len(self._failures) >= _MAX_KEYS:
            del self._failures[next(iter(self._failures))]


_guard = LoginGuard()


def get_login_guard() -> LoginGuard:
    return _guard


def reset_login_guard(*, clock: Callable[[], float] | None = None) -> LoginGuard:
    """换一个全新的限流器（测试用）；clock 为空时用 time.monotonic。"""
    global _guard
    _guard = LoginGuard(clock) if clock is not None else LoginGuard()
    return _guard


def client_key(request: Request) -> str:
    return get_remote_ip(request)


def rate_limited_response(retry_after: int) -> JSONResponse:
    return JSONResponse(
        build_forward_response(False, "too many failed login attempts", code="LOGIN_RATE_LIMITED"),
        status_code=429,
        headers={"Retry-After": str(retry_after)},
    )


def admit_login_attempt(request: Request) -> tuple[str, JSONResponse | None]:
    """放行前先记一次失败，成功后再清零。

    检查和占位之间没有 await，同一来源并发的请求最多只有 MAX_FAILURES 个能打到 MediaHelp。
    """
    key = client_key(request)
    guard = get_login_guard()
    retry = guard.retry_after(key)
    if retry:
        # 只改这一组的结论行（⚠️ 而不是 ✅ 完成），不再单独记一条：被锁期间每个请求都会走到这里。
        biz.set_result("warn", "已拒绝（失败次数过多，429，未请求 MediaHelp）", 来源IP=key, retry_after=retry)
        return key, rate_limited_response(retry)
    guard.record_failure(key)
    return key, None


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
