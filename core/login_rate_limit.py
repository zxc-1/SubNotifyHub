"""登录失败限流（进程内，单容器部署够用）。

同一个 key（来源 IP）在 WINDOW_SEC 内失败 MAX_FAILURES 次后锁定，最早一次失败移出窗口后自动解锁，
登录成功清零。调用方在放行前先 record_failure 占位、成功后 reset：检查和占位之间不能有 await，
这样同一来源并发的请求最多只有 MAX_FAILURES 个能真正去校验密码。

每个登录入口各用一个实例（管理后台、Forward/Rex 测试登录），一处失败不会锁住另一处。
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable

MAX_FAILURES = 5
WINDOW_SEC = 600.0
_MAX_KEYS = 4096


class LoginRateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._failures: dict[str, deque[float]] = {}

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

    def record_failure(self, key: str) -> float:
        """记一次失败，返回这次的时间戳；事后发现不该计入时用它 release。"""
        now = self._clock()
        stamps = self._recent(key, now)
        if stamps is None:
            if len(self._failures) >= _MAX_KEYS:
                self._evict(now)
            stamps = self._failures[key] = deque(maxlen=MAX_FAILURES)
        stamps.append(now)
        return now

    def release(self, key: str, stamp: float) -> None:
        """撤回放行前记下的那次失败（服务端出错、上游连不上这类不怪用户的情况）。"""
        stamps = self._failures.get(key)
        if stamps is None or stamp not in stamps:
            return
        stamps.remove(stamp)
        if not stamps:
            del self._failures[key]

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)

    def _evict(self, now: float) -> None:
        for key in list(self._failures):
            self._recent(key, now)
        while len(self._failures) >= _MAX_KEYS:
            del self._failures[next(iter(self._failures))]


def retry_after_minutes(retry_after: int) -> int:
    """给用户看的等待分钟数：向上取整，至少 1 分钟。"""
    return max(1, math.ceil(retry_after / 60))
