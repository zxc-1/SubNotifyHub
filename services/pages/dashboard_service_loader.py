from __future__ import annotations

from typing import Any

from core.logging import best_effort_log
from services.pages.dashboard.assemblers import build_service_label, build_weekly_from_recent_items
from services.pages.dashboard.providers_emby import load_emby_recent_added
from services.pages.dashboard.providers_health import get_service_health
from services.pages.view_models import WeeklyVM, logger


def _safe_bool_setting(cur_settings: Any, *names: str) -> bool:
    try:
        return any(str(getattr(cur_settings, name, "") or "").strip() for name in names)
    except Exception:
        return False


def _telegram_mode_label(cur_settings: Any) -> str:
    try:
        telegram_mode = str(getattr(cur_settings, "TG_BOT_MODE", "polling") or "polling").lower()
    except Exception:
        telegram_mode = "polling"
    return "Polling" if telegram_mode == "polling" else "Webhook"


def _service_config_flags(cur_settings: Any) -> dict[str, bool]:
    return {
        "emby": _safe_bool_setting(cur_settings, "EMBY_BASE_URL") and _safe_bool_setting(cur_settings, "EMBY_API_KEY"),
        "telegram": _safe_bool_setting(cur_settings, "TG_BOT_TOKEN"),
        "cloud115": _safe_bool_setting(cur_settings, "CLOUD115_COOKIE"),
        "mediahelp": _safe_bool_setting(cur_settings, "MEDIAHELP_BASE", "MEDIAHELP_BASE_URL"),
    }


def _hotlist_stats_patch() -> dict[str, Any]:
    try:
        from douban_hotlist.store import list_subscriptions

        subscriptions = list_subscriptions() or []
        active_lists = {sub.get("list_key") for sub in subscriptions if isinstance(sub, dict) and sub.get("list_key")}
        return {"hotlist_count": len(subscriptions), "active_lists": len(active_lists)}
    except Exception:
        best_effort_log(logger, "获取豆瓣热榜订阅统计失败（已降级）", throttle_key="vm_hotlist")
        return {}


def _stats_patch(cur_settings: Any, *, recent_total: int) -> dict[str, Any]:
    stats_patch: dict[str, Any] = {"recent_count": int(recent_total or 0)}
    if str(getattr(cur_settings, "CLOUD115_COOKIE", "") or "").strip():
        stats_patch["cloud_status"] = "已配置"
        stats_patch["cloud_detail"] = "等待健康检查"
    stats_patch.update(_hotlist_stats_patch())
    return stats_patch


def _service_health_map(health: Any) -> dict[str, dict[str, Any]]:
    services_health = (health or {}).get("services", None) if isinstance(health, dict) else None
    return {
        "emby": get_service_health(services_health, "emby"),
        "telegram": get_service_health(services_health, "telegram"),
        "cloud115": get_service_health(services_health, "cloud115"),
        "mediahelp": get_service_health(services_health, "mediahelp"),
    }


def _base_services_patch(
    flags: dict[str, bool],
    healths: dict[str, dict[str, Any]],
    *,
    runtime_mediahelp: dict[str, Any] | None,
    telegram_mode_label: str,
) -> dict[str, Any]:
    return {
        "emby": bool(healths["emby"].get("ok")) if healths["emby"] else bool(flags["emby"]),
        "telegram": bool(healths["telegram"].get("ok")) if healths["telegram"] else bool(flags["telegram"]),
        "telegram_mode": telegram_mode_label,
        "cloud115": bool(healths["cloud115"].get("ok")) if healths["cloud115"] else bool(flags["cloud115"]),
        "mediahelp": (bool(healths["mediahelp"].get("ok")) if healths["mediahelp"] else bool((runtime_mediahelp or {}).get("have_token", False))),
    }


def _add_standard_service_label(
    services_patch: dict[str, Any],
    *,
    key: str,
    configured: bool,
    health: dict[str, Any],
) -> None:
    label, detail = build_service_label(
        configured=configured,
        ok=bool(health.get("ok")) if health else services_patch[key],
        latency_ms=int(health.get("latency_ms") or 0),
        err=str(health.get("error") or ""),
    )
    services_patch[f"{key}_label"] = label
    services_patch[f"{key}_detail"] = detail


def _add_telegram_label(
    services_patch: dict[str, Any],
    *,
    configured: bool,
    health: dict[str, Any],
    mode_label: str,
) -> None:
    telegram_ok = bool(health.get("ok")) if health else services_patch["telegram"]
    label, detail = build_service_label(
        configured=configured,
        ok=telegram_ok,
        latency_ms=int(health.get("latency_ms") or 0),
        err=str(health.get("error") or ""),
    )
    services_patch["telegram_label"] = mode_label if configured and telegram_ok else (f"{mode_label} · {label}" if configured else "未配置")
    services_patch["telegram_detail"] = detail


def _add_mediahelp_label(
    services_patch: dict[str, Any],
    *,
    configured: bool,
    health: dict[str, Any],
) -> None:
    mediahelp_ok = bool(health.get("ok")) if health else services_patch["mediahelp"]
    mediahelp_err = str(health.get("error") or "") if health else ("token_missing" if configured and not services_patch["mediahelp"] else "")
    label, detail = build_service_label(
        configured=configured,
        ok=mediahelp_ok,
        latency_ms=int(health.get("latency_ms") or 0) if health else 0,
        err=mediahelp_err,
    )
    services_patch["mediahelp_label"] = "待刷新" if configured and not mediahelp_ok and mediahelp_err == "token_missing" else label
    services_patch["mediahelp_detail"] = "" if services_patch["mediahelp_label"] == "待刷新" else detail


def _add_service_labels(
    services_patch: dict[str, Any],
    *,
    flags: dict[str, bool],
    healths: dict[str, dict[str, Any]],
    telegram_mode_label: str,
) -> None:
    _add_standard_service_label(services_patch, key="emby", configured=flags["emby"], health=healths["emby"])
    _add_telegram_label(services_patch, configured=flags["telegram"], health=healths["telegram"], mode_label=telegram_mode_label)
    _add_standard_service_label(services_patch, key="cloud115", configured=flags["cloud115"], health=healths["cloud115"])
    _add_mediahelp_label(services_patch, configured=flags["mediahelp"], health=healths["mediahelp"])


def _weekly_from_emby_recent(emby_recent: list[dict[str, Any]]) -> WeeklyVM:
    weekly = WeeklyVM()
    for item in emby_recent:
        media_type = str(item.get("Type") or "").lower()
        if media_type == "movie":
            weekly.movie += 1
        elif media_type in {"episode", "series"}:
            weekly.series += 1
        else:
            weekly.other += 1
        weekly.total += 1
    return weekly


async def _weekly_context(*, app: Any, cur_settings: Any, recent_items: list[Any]) -> WeeklyVM:
    emby_recent = await load_emby_recent_added(app=app, cur_settings=cur_settings, days=7)
    if emby_recent:
        return _weekly_from_emby_recent(emby_recent)
    return build_weekly_from_recent_items(recent_items)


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

    stats_patch = _stats_patch(cur_settings, recent_total=recent_total)
    telegram_mode_label = _telegram_mode_label(cur_settings)
    flags = _service_config_flags(cur_settings)
    healths = _service_health_map(health)
    services_patch = _base_services_patch(
        flags,
        healths,
        runtime_mediahelp=runtime_mediahelp,
        telegram_mode_label=telegram_mode_label,
    )
    _add_service_labels(services_patch, flags=flags, healths=healths, telegram_mode_label=telegram_mode_label)
    weekly = await _weekly_context(app=app, cur_settings=cur_settings, recent_items=recent_items)

    return {"services": services_patch, "stats": stats_patch, "weekly": weekly}
