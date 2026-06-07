from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from core.logging import best_effort_log
from core.time_utils import parse_iso_datetime_utc
from services.pages.view_models import logger


def _emby_settings(cur_settings: Any) -> tuple[str, str]:
    base = str(getattr(cur_settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
    api_key = str(getattr(cur_settings, "EMBY_API_KEY", "") or "").strip()
    return base, api_key


def _http_client_from_app(app: Any) -> Any:
    try:
        core_ctx = getattr(app.state, "ctx", None)
        return getattr(core_ctx, "http_client", None) if core_ctx is not None else getattr(app.state, "http_client", None)
    except Exception:
        return None


async def _emby_first_user_id(http: Any, *, base: str, api_key: str, timeout: float) -> str:
    users_resp = await http.get(f"{base}/Users", params={"api_key": api_key}, timeout=timeout)
    if int(users_resp.status_code) >= 400:
        return ""
    users = users_resp.json() or []
    if not users:
        return ""
    return str(users[0].get("Id") or users[0].get("id") or "").strip()


def _recent_added_params(api_key: str) -> dict[str, Any]:
    return {
        "SortBy": "DateCreated",
        "SortOrder": "Descending",
        "Limit": 2000,
        "Fields": "DateCreated,Type",
        "IncludeItemTypes": "Movie,Series,Episode",
        "Recursive": "true",
        "Filters": "IsNotFolder",
        "api_key": api_key,
    }


def _parse_recent_added_dt(item: dict[str, Any]) -> datetime | None:
    try:
        dt = parse_iso_datetime_utc(item["DateCreated"])
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except Exception:
        logger.warn_once(
            "⚠️ 已忽略异常并继续执行：weekly 时间解析发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查 Emby 返回时间格式。",
            key="ignored:dashboard_weekly_parse",
            site="dashboard.providers_emby.load_emby_recent_added",
            exc_info=True,
        )
        return None


def _recent_added_items(payload: Any, *, cutoff: datetime) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in (payload.get("Items") or []) if isinstance(payload, dict) else []:
        if not isinstance(item, dict) or not item.get("DateCreated"):
            continue
        dt = _parse_recent_added_dt(item)
        if dt is None:
            continue
        if dt < cutoff:
            break
        item["_dt"] = dt
        out.append(item)
    return out


async def load_emby_recent_added(*, app: Any, cur_settings: Any, days: int = 7) -> list[dict[str, Any]]:
    try:
        base, api_key = _emby_settings(cur_settings)
        if not base or not api_key or app is None:
            return []
        http = _http_client_from_app(app)
        if http is None:
            return []

        user_id = await _emby_first_user_id(http, base=base, api_key=api_key, timeout=6.0)
        if not user_id:
            return []

        cutoff = datetime.now(timezone.utc) - timedelta(days=int(days))
        items_resp = await http.get(f"{base}/Users/{user_id}/Items", params=_recent_added_params(api_key), timeout=12.0)
        if int(items_resp.status_code) >= 400:
            return []
        payload = items_resp.json() or {}
        return _recent_added_items(payload, cutoff=cutoff)
    except Exception:
        best_effort_log(logger, "获取 Emby 最近添加失败（已降级）", throttle_key="vm_recent")
        return []
