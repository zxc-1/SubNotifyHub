from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable


@dataclass(slots=True)
class HDHiveCheckinPlan:
    mode: str
    should_continue_loop: bool
    should_execute: bool
    next_run_at: datetime | None = None
    owner: str = "planner"


class HDHiveCheckinPlanner:
    def __init__(
        self,
        *,
        stop_evt: asyncio.Event,
        get_settings: Callable[[], Any],
        validate_cron_expr: Callable[[str], tuple[bool, str | None]],
        next_run_after: Callable[..., datetime],
        plan_next_random_run: Callable[..., Awaitable[datetime]],
        sleep_until: Callable[[asyncio.Event, datetime], Awaitable[bool]],
        set_schedule_cache: Callable[[dict[str, Any]], Awaitable[None]],
        logger: Any,
    ) -> None:
        self._stop_evt = stop_evt
        self._get_settings = get_settings
        self._validate_cron_expr = validate_cron_expr
        self._next_run_after = next_run_after
        self._plan_next_random_run = plan_next_random_run
        self._sleep_until = sleep_until
        self._set_schedule_cache = set_schedule_cache
        self._logger = logger

    async def _wait_backoff(self, *, seconds: float) -> bool:
        try:
            await asyncio.wait_for(self._stop_evt.wait(), timeout=seconds)
            return True
        except asyncio.TimeoutError:
            return self._stop_evt.is_set()

    async def plan(self) -> HDHiveCheckinPlan:
        settings = self._get_settings()
        mode = str(getattr(settings, "HDHIVE_CHECKIN_SCHEDULE_MODE", "random") or "random").strip().lower()
        now = datetime.now()

        if mode == "cron":
            cron_expr = str(getattr(settings, "HDHIVE_CHECKIN_CRON", "") or "").strip() or "5 9 * * *"
            ok, err = self._validate_cron_expr(cron_expr)
            if not ok:
                # 不退出循环：配置页改对之后，下一次重试就按新的 Cron 排期，不用重启。
                self._logger.warn(
                    "⚠️ HDHive 自动签到 cron 无效：本轮不签到，10 分钟后按最新配置重试。建议：在配置页修正 cron 或改用随机模式。",
                    cron=cron_expr,
                    error=err,
                )
                stopped = await self._wait_backoff(seconds=600)
                return HDHiveCheckinPlan(mode=mode, should_continue_loop=not stopped, should_execute=False)

            try:
                next_run_at = self._next_run_after(cron_expr, after=now)
            except Exception as exc:
                self._logger.warn(
                    "⚠️ HDHive 自动签到 cron 解析失败：将在 10 分钟后重试。建议：检查 cron 表达式格式（5 段）或改用随机模式。",
                    cron=cron_expr,
                    exc=exc,
                )
                stopped = await self._wait_backoff(seconds=600)
                return HDHiveCheckinPlan(mode=mode, should_continue_loop=not stopped, should_execute=False)

            self._logger.info("ℹ️ HDHive 自动签到：已计算下一次执行时间（cron）。", next_run=next_run_at.isoformat(), cron=cron_expr)
            schedule_kv = {"mode": "cron", "cron": cron_expr, "next_run_at": next_run_at.isoformat(), "updated_at": now.isoformat()}
            try:
                await self._set_schedule_cache(schedule_kv)
            except Exception:
                self._logger.warn_once(
                    "⚠️ HDHive 自动签到：写入调度缓存失败（不影响本轮执行）。影响：管理页可能看不到下一次执行时间。",
                    key="hdhive:checkin_schedule_cache_write_failed",
                    mode="cron",
                    cron=cron_expr,
                    next_run=next_run_at.isoformat(),
                    exc_info=True,
                )

            stopped = await self._sleep_until(self._stop_evt, next_run_at)
            if stopped:
                return HDHiveCheckinPlan(mode=mode, should_continue_loop=False, should_execute=False, next_run_at=next_run_at)

            return HDHiveCheckinPlan(mode=mode, should_continue_loop=True, should_execute=True, next_run_at=next_run_at)

        window_start = str(getattr(settings, "HDHIVE_CHECKIN_RANDOM_WINDOW_START", "08:00") or "08:00").strip() or "08:00"
        window_end = str(getattr(settings, "HDHIVE_CHECKIN_RANDOM_WINDOW_END", "22:00") or "22:00").strip() or "22:00"

        try:
            next_run_at = await self._plan_next_random_run(now=now, window_start=window_start, window_end=window_end)
        except Exception:
            self._logger.warn(
                "⚠️ HDHive 自动签到：无法安排下一次随机执行时间，将在 10 分钟后重试。"
                "建议：检查 HDHIVE_CHECKIN_RANDOM_WINDOW_START/END 是否为 HH:MM 且开始早于结束。",
                开始=window_start,
                结束=window_end,
            )
            stopped = await self._wait_backoff(seconds=600)
            return HDHiveCheckinPlan(mode=mode, should_continue_loop=not stopped, should_execute=False)

        self._logger.info(
            "ℹ️ HDHive 自动签到：已在时间窗口内随机安排下一次执行时间。",
            next_run=next_run_at.isoformat(),
            时间窗口=f"{window_start}-{window_end}",
        )
        stopped = await self._sleep_until(self._stop_evt, next_run_at)
        if stopped:
            return HDHiveCheckinPlan(mode=mode, should_continue_loop=False, should_execute=False, next_run_at=next_run_at)

        return HDHiveCheckinPlan(mode=mode, should_continue_loop=True, should_execute=True, next_run_at=next_run_at)
