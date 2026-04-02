from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from core.time_utils import parse_iso_datetime_utc
from services.pages.view_models import WeeklyVM, logger


def build_service_label(*, configured: bool, ok: bool, latency_ms: int = 0, err: str = "") -> tuple[str, str]:
    if not configured:
        return "未配置", ""
    if ok:
        return (f"OK {int(latency_ms)}ms", "") if latency_ms else ("OK", "")
    error = str(err or "").strip()
    if error.startswith("http_"):
        error = error.replace("http_", "HTTP ")
    if error == "unauthorized":
        error = "未授权/过期"
    if error == "no_response":
        error = "无响应"
    if error == "token_missing":
        error = "待刷新"
    if len(error) > 20:
        error = error[:20] + "…"
    return (f"FAIL: {error}", str(err or "")) if error else ("FAIL", str(err or ""))


def build_weekly_from_recent_items(recent_items: list[Any]) -> WeeklyVM:
    weekly = WeeklyVM()
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    for item in recent_items:
        try:
            added_at = getattr(item, "added_at", None)
            if not added_at:
                continue
            if isinstance(added_at, str):
                added_at = parse_iso_datetime_utc(added_at)
            if not isinstance(added_at, datetime):
                continue
            added_at = added_at.replace(tzinfo=timezone.utc) if added_at.tzinfo is None else added_at.astimezone(timezone.utc)
            if added_at <= week_ago:
                continue
            media_type = (getattr(item, "media_type", "") or "").lower()
            if media_type == "movie":
                weekly.movie += 1
            elif media_type in {"episode", "series"}:
                weekly.series += 1
            else:
                weekly.other += 1
            weekly.total += 1
        except Exception:
            logger.warn_once(
                "⚠️ 已忽略异常并继续执行：weekly fallback 统计发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查 recent store 条目字段。",
                key="ignored:dashboard_weekly_fallback",
                site="dashboard.assemblers.build_weekly_from_recent_items",
                exc_info=True,
            )
    return weekly
