"""未授权私聊提示的限频（进程内，单容器部署够用）。

陌生人每发一条消息都回一遍提示，等于替别人刷 Bot 的发送额度；同一个 user_id 在
COOLDOWN_SEC 内只回一次。最多记 MAX_TRACKED_USERS 个用户，满了先丢最早提示过的。
"""

from __future__ import annotations

import time
from collections.abc import Callable

COOLDOWN_SEC = 3600.0
MAX_TRACKED_USERS = 1024


class UnauthorizedNotice:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        # 按最近一次提示的时间排序：重新提示时先删再插，最早的永远在最前面。
        self._last_notice: dict[int, float] = {}

    def should_notify(self, user_id: int) -> bool:
        """需要回提示时返回 True 并记下时间；冷却期内返回 False。"""
        now = self._clock()
        last = self._last_notice.get(user_id)
        if last is not None and now - last < COOLDOWN_SEC:
            return False
        self._last_notice.pop(user_id, None)
        while self._last_notice and len(self._last_notice) >= MAX_TRACKED_USERS:
            del self._last_notice[next(iter(self._last_notice))]
        self._last_notice[user_id] = now
        return True


_notice = UnauthorizedNotice()


def get_unauthorized_notice() -> UnauthorizedNotice:
    return _notice


def reset_unauthorized_notice(*, clock: Callable[[], float] | None = None) -> UnauthorizedNotice:
    """换一个全新的限频器（测试用）；clock 为空时用 time.monotonic。"""
    global _notice
    _notice = UnauthorizedNotice(clock) if clock is not None else UnauthorizedNotice()
    return _notice
