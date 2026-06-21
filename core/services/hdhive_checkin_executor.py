from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable

from .hdhive_checkin_planner import HDHiveCheckinPlan


def _settings_bool(value: object, *, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    raw = str(value).strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off", ""}:
        return False
    return bool(value)


@dataclass(slots=True)
class HDHiveCheckinExecutionResult:
    results: list[dict[str, Any]]
    owner: str = "executor"


class HDHiveCheckinExecutor:
    def __init__(
        self,
        *,
        run_checkin: Callable[[str], Awaitable[list[dict[str, Any]]]],
        mark_random_ran: Callable[[datetime], Awaitable[None]],
        apply_notify_policy: Callable[[list[dict[str, Any]]], Awaitable[tuple[int, list[dict[str, Any]], list[str]]]],
        build_notify_text: Callable[..., str],
        notify: Callable[[str], Awaitable[Any]],
        get_settings: Callable[[], Any],
        logger: Any,
    ) -> None:
        self._run_checkin = run_checkin
        self._mark_random_ran = mark_random_ran
        self._apply_notify_policy = apply_notify_policy
        self._build_notify_text = build_notify_text
        self._notify = notify
        self._get_settings = get_settings
        self._logger = logger

    async def execute(self, *, plan: HDHiveCheckinPlan) -> HDHiveCheckinExecutionResult:
        results = await self._run_checkin(plan.mode)

        if plan.mode != "cron":
            await self._mark_random_ran(datetime.now())

        if not results:
            return HDHiveCheckinExecutionResult(results=[])

        suppressed_fail_n, alert_failures, recovered = await self._apply_notify_policy(results)

        settings = self._get_settings()
        notify_always = _settings_bool(getattr(settings, "HDHIVE_CHECKIN_NOTIFY_ALWAYS", True), default=True)
        if (not notify_always) and (not alert_failures) and (not recovered):
            return HDHiveCheckinExecutionResult(results=results)

        text = self._build_notify_text(
            results,
            suppressed_fail_n=suppressed_fail_n,
            alert_failures=alert_failures,
            recovered=recovered,
        )
        try:
            await self._notify(text)
        except Exception:
            self._logger.warn("⚠️ HDHive 自动签到：推送通知失败，已忽略（不影响签到结果）。建议：检查 TG_BOT_TOKEN/chat_id/网络连通性。", exc_info=True)

        return HDHiveCheckinExecutionResult(results=results)
