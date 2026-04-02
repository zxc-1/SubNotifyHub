from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from core.logging import best_effort_log
from core.time_utils import parse_iso_datetime_utc
from services.pages.view_models import WeeklyVM, logger


def _label(*, configured: bool, ok: bool, latency_ms: int = 0, err: str = "") -> tuple[str, str]:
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


def _get_service_health(services: Any, name: str) -> dict[str, Any]:
    try:
        if isinstance(services, dict):
            value = services.get(name)
            if isinstance(value, dict):
                return value
    except Exception:
        logger.warn_once(
            "⚠️ 已忽略异常并继续执行：service health 读取发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查 dashboard_health 结构。",
            key=f"ignored:dashboard_service_health:{name}",
            site="dashboard_service_loader._get_service_health",
            exc_info=True,
        )
    return {}


async def _load_emby_recent_added(*, app: Any, cur_settings: Any, days: int = 7) -> list[dict[str, Any]]:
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
                    site="dashboard_service_loader._load_emby_recent_added",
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


def _build_weekly_from_recent_items(recent_items: list[Any]) -> WeeklyVM:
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
                site="dashboard_service_loader._build_weekly_from_recent_items",
                exc_info=True,
            )
    return weekly


async def load_dashboard_service_context(
    *,
    app: Any,
    cur_settings: Any,
    runtime_mediahelp: dict[str, Any] | None,
    health: Any,
    recent_context_task: Any,
    recent_total: int,
) -> dict[str, Any]:
    recent_context = await recent_context_task
    recent_items = list((recent_context or {}).get("recent_items") or [])

    stats_patch: dict[str, Any] = {"recent_count": int(recent_total or 0)}
    if str(getattr(cur_settings, "CLOUD115_COOKIE", "") or "").strip():
        stats_patch["cloud_status"] = "已配置"
        stats_patch["cloud_detail"] = "等待健康检查"

    try:
        from douban_hotlist.store import list_subscriptions

        subscriptions = list_subscriptions() or []
        stats_patch["hotlist_count"] = len(subscriptions)
        stats_patch["active_lists"] = len({sub.get("list_key") for sub in subscriptions if isinstance(sub, dict) and sub.get("list_key")})
    except Exception:
        best_effort_log(logger, "获取豆瓣热榜订阅统计失败（已降级）", throttle_key="vm_hotlist")

    try:
        telegram_mode = str(getattr(cur_settings, "TG_BOT_MODE", "polling") or "polling").lower()
    except Exception:
        telegram_mode = "polling"
    telegram_mode_label = "Polling" if telegram_mode == "polling" else "Webhook"

    try:
        emby_cfg = bool((getattr(cur_settings, "EMBY_BASE_URL", "") or "").strip() and (getattr(cur_settings, "EMBY_API_KEY", "") or "").strip())
    except Exception:
        emby_cfg = False
    try:
        tg_cfg = bool((getattr(cur_settings, "TG_BOT_TOKEN", "") or "").strip())
    except Exception:
        tg_cfg = False
    try:
        c115_cfg = bool((getattr(cur_settings, "CLOUD115_COOKIE", "") or "").strip())
    except Exception:
        c115_cfg = False
    try:
        mediahelp_base = str(getattr(cur_settings, "MEDIAHELP_BASE", "") or getattr(cur_settings, "MEDIAHELP_BASE_URL", "") or "").strip()
    except Exception:
        mediahelp_base = ""
    mh_cfg = bool(mediahelp_base)

    services_health = (health or {}).get("services", None) if isinstance(health, dict) else None
    emby_h = _get_service_health(services_health, "emby")
    tg_h = _get_service_health(services_health, "telegram")
    c115_h = _get_service_health(services_health, "cloud115")
    mh_h = _get_service_health(services_health, "mediahelp")

    services_patch = {
        "emby": bool(emby_h.get("ok")) if emby_h else bool(emby_cfg),
        "telegram": bool(tg_h.get("ok")) if tg_h else bool(tg_cfg),
        "telegram_mode": telegram_mode_label,
        "cloud115": bool(c115_h.get("ok")) if c115_h else bool(c115_cfg),
        "mediahelp": bool(mh_h.get("ok")) if mh_h else bool((runtime_mediahelp or {}).get("have_token", False)),
    }

    label, detail = _label(
        configured=emby_cfg,
        ok=bool(emby_h.get("ok")) if emby_h else services_patch["emby"],
        latency_ms=int(emby_h.get("latency_ms") or 0),
        err=str(emby_h.get("error") or ""),
    )
    services_patch["emby_label"] = label
    services_patch["emby_detail"] = detail

    telegram_ok = bool(tg_h.get("ok")) if tg_h else services_patch["telegram"]
    label, detail = _label(configured=tg_cfg, ok=telegram_ok, latency_ms=int(tg_h.get("latency_ms") or 0), err=str(tg_h.get("error") or ""))
    services_patch["telegram_label"] = telegram_mode_label if tg_cfg and telegram_ok else (f"{telegram_mode_label} · {label}" if tg_cfg else "未配置")
    services_patch["telegram_detail"] = detail

    label, detail = _label(
        configured=c115_cfg,
        ok=bool(c115_h.get("ok")) if c115_h else services_patch["cloud115"],
        latency_ms=int(c115_h.get("latency_ms") or 0),
        err=str(c115_h.get("error") or ""),
    )
    services_patch["cloud115_label"] = label
    services_patch["cloud115_detail"] = detail

    mediahelp_ok = bool(mh_h.get("ok")) if mh_h else services_patch["mediahelp"]
    mediahelp_err = str(mh_h.get("error") or "") if mh_h else ("token_missing" if mh_cfg and not services_patch["mediahelp"] else "")
    label, detail = _label(configured=mh_cfg, ok=mediahelp_ok, latency_ms=int(mh_h.get("latency_ms") or 0) if mh_h else 0, err=mediahelp_err)
    if mh_cfg and not mediahelp_ok and mediahelp_err == "token_missing":
        services_patch["mediahelp_label"] = "待刷新"
        services_patch["mediahelp_detail"] = ""
    else:
        services_patch["mediahelp_label"] = label
        services_patch["mediahelp_detail"] = detail

    weekly = WeeklyVM()
    emby_recent = await _load_emby_recent_added(app=app, cur_settings=cur_settings, days=7)
    if emby_recent:
        for item in emby_recent:
            media_type = str(item.get("Type") or "").lower()
            if media_type == "movie":
                weekly.movie += 1
            elif media_type in {"episode", "series"}:
                weekly.series += 1
            else:
                weekly.other += 1
            weekly.total += 1
    else:
        weekly = _build_weekly_from_recent_items(recent_items)

    return {"services": services_patch, "stats": stats_patch, "weekly": weekly}
