from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable

from .hdhive_checkin_planner import HDHiveCheckinPlan


@dataclass(slots=True)
class HDHiveCheckinLockDecision:
    should_execute: bool
    owner: str = "lock"


class HDHiveCheckinLock:
    def __init__(
        self,
        *,
        try_write_lock: Callable[[str, dict[str, Any]], Awaitable[bool]],
        cache_get: Callable[[str], Awaitable[Any]],
        on_random_skip: Callable[[datetime], Awaitable[None]],
        logger: Any,
    ) -> None:
        self._try_write_lock = try_write_lock
        self._cache_get = cache_get
        self._on_random_skip = on_random_skip
        self._logger = logger

    async def acquire(self, *, plan: HDHiveCheckinPlan) -> HDHiveCheckinLockDecision:
        run_ts = datetime.now()
        lock_key = f"hdhive:checkin:runlock:{run_ts.date().isoformat()}"
        got_lock = False
        try:
            got_lock = await self._try_write_lock(
                lock_key,
                {"started_at": run_ts.isoformat(timespec="seconds"), "mode": plan.mode},
            )
        except Exception:
            self._logger.warn(
                "⚠️ HDHive 自动签到：写入“每日执行锁”时发生异常，"
                "无法确认是否会重复运行。为避免漏签，本次仍将继续执行。"
                "建议：检查 TG_BOT_DB_PATH/磁盘空间/SQLite 权限。",
                执行锁=lock_key,
                exc_info=True,
            )
            got_lock = True

        if got_lock:
            return HDHiveCheckinLockDecision(should_execute=True)

        try:
            existing = await self._cache_get(lock_key)
        except Exception:
            self._logger.warn(
                "⚠️ HDHive 自动签到：未能写入“每日执行锁”，"
                "也无法读取现有锁（可能是数据库异常）。为避免漏签，"
                "本次仍将继续执行，但可能会出现重复运行。"
                "建议：检查 TG_BOT_DB_PATH/磁盘空间/权限。",
                执行锁=lock_key,
                exc_info=True,
            )
            return HDHiveCheckinLockDecision(should_execute=True)
        if existing:
            self._logger.info(
                "ℹ️ HDHive 自动签到：检测到今日已由其他实例执行，本次跳过（避免重复签到）。",
                执行锁=lock_key,
                已执行=existing,
            )
            if plan.mode != "cron":
                await self._on_random_skip(run_ts)
            return HDHiveCheckinLockDecision(should_execute=False)

        self._logger.warn(
            "⚠️ HDHive 自动签到：未能写入“每日执行锁”，"
            "也无法读取现有锁（可能是数据库异常）。为避免漏签，"
            "本次仍将继续执行，但可能会出现重复运行。"
            "建议：检查 TG_BOT_DB_PATH/磁盘空间/权限。",
            执行锁=lock_key,
        )
        return HDHiveCheckinLockDecision(should_execute=True)
