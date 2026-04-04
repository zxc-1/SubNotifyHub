from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from core.logging import best_effort_log
from core.time_utils import parse_iso_datetime_utc
from services.pages.view_models import logger


async def load_emby_recent_added(*, app: Any, cur_settings: Any, days: int = 7) -> list[dict[str, Any]]:
    try:
        base = str(getattr(cur_settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
        api_key = str(getattr(cur_settings, "EMBY_API_KEY", "") or "").strip()
        if not base or not api_key or app is None:
            return []
        try:
            core_ctx = getattr(app.state, "ctx", None)
            http = getattr(core_ctx, "http_client", None) if core_ctx is not None else getattr(app.state, "http_client", None)
        except Exception:
            http = None
        if http is None:
            return []

        users_resp = await http.get(f"{base}/Users", params={"api_key": api_key}, timeout=6.0)
        if int(users_resp.status_code) >= 400:
            return []
        users = users_resp.json() or []
        if not users:
            return []
        user_id = str(users[0].get("Id") or users[0].get("id") or "").strip()
        if not user_id:
            return []

        cutoff = datetime.now(timezone.utc) - timedelta(days=int(days))
        params = {
            "SortBy": "DateCreated",
            "SortOrder": "Descending",
            "Limit": 2000,
            "Fields": "DateCreated,Type",
            "IncludeItemTypes": "Movie,Series,Episode",
            "Recursive": "true",
            "Filters": "IsNotFolder",
            "api_key": api_key,
        }
        items_resp = await http.get(f"{base}/Users/{user_id}/Items", params=params, timeout=12.0)
        if int(items_resp.status_code) >= 400:
            return []
        payload = items_resp.json() or {}
        out: list[dict[str, Any]] = []
        for item in (payload.get("Items") or []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict) or not item.get("DateCreated"):
                continue
            try:
                dt = parse_iso_datetime_utc(item["DateCreated"])
                dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
            except Exception:
                logger.warn_once(
                    "⚠️ 已忽略异常并继续执行：weekly 时间解析发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查 Emby 返回时间格式。",
                    key="ignored:dashboard_weekly_parse",
                    site="dashboard.providers_emby.load_emby_recent_added",
                    exc_info=True,
                )
                continue
            if dt < cutoff:
                break
            item["_dt"] = dt
            out.append(item)
        return out
    except Exception:
        best_effort_log(logger, "获取 Emby 最近添加失败（已降级）", throttle_key="vm_recent")
        return []
