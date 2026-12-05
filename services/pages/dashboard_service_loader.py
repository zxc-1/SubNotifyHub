from __future__ import annotations

from typing import Any

from application.usecases.subscription_entrypoints import native_selected, native_status
from core.logging import best_effort_log
from services.pages.dashboard.assemblers import build_service_label, build_weekly_from_recent_items
from services.pages.dashboard.providers_emby import load_emby_recent_added
from services.pages.dashboard.providers_health import get_service_health
from services.pages.view_models import WeeklyVM, logger


async def load_dashboard_service_context(  # noqa: C901  # modularity: ignore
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

    stats_patch: dict[str, Any] = {"recent_count": _safe_int(recent_total)}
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
    emby_h = get_service_health(services_health, "emby")
    tg_h = get_service_health(services_health, "telegram")
    c115_h = get_service_health(services_health, "cloud115")
    mh_h = get_service_health(services_health, "mediahelp")

    services_patch = {
        "emby": bool(emby_h.get("ok")) if emby_h else bool(emby_cfg),
        "telegram": bool(tg_h.get("ok")) if tg_h else bool(tg_cfg),
        "telegram_mode": telegram_mode_label,
        "cloud115": bool(c115_h.get("ok")) if c115_h else bool(c115_cfg),
        "mediahelp": bool(mh_h.get("ok")) if mh_h else bool((runtime_mediahelp or {}).get("have_token", False)),
    }

    label, detail = build_service_label(
        configured=emby_cfg,
        ok=bool(emby_h.get("ok")) if emby_h else services_patch["emby"],
        latency_ms=_safe_int(emby_h.get("latency_ms")),
        err=str(emby_h.get("error") or ""),
    )
    services_patch["emby_label"] = label
    services_patch["emby_detail"] = detail

    telegram_ok = bool(tg_h.get("ok")) if tg_h else services_patch["telegram"]
    label, detail = build_service_label(configured=tg_cfg, ok=telegram_ok, latency_ms=_safe_int(tg_h.get("latency_ms")), err=str(tg_h.get("error") or ""))
    services_patch["telegram_label"] = telegram_mode_label if tg_cfg and telegram_ok else (f"{telegram_mode_label} · {label}" if tg_cfg else "未配置")
    services_patch["telegram_detail"] = detail

    label, detail = build_service_label(
        configured=c115_cfg,
        ok=bool(c115_h.get("ok")) if c115_h else services_patch["cloud115"],
        latency_ms=_safe_int(c115_h.get("latency_ms")),
        err=str(c115_h.get("error") or ""),
    )
    services_patch["cloud115_label"] = label
    services_patch["cloud115_detail"] = detail

    mediahelp_ok = bool(mh_h.get("ok")) if mh_h else services_patch["mediahelp"]
    mediahelp_err = str(mh_h.get("error") or "") if mh_h else ("token_missing" if mh_cfg and not services_patch["mediahelp"] else "")
    label, detail = build_service_label(configured=mh_cfg, ok=mediahelp_ok, latency_ms=_safe_int(mh_h.get("latency_ms")) if mh_h else 0, err=mediahelp_err)
    if mh_cfg and not mediahelp_ok and mediahelp_err == "token_missing":
        services_patch["mediahelp_label"] = "待刷新"
        services_patch["mediahelp_detail"] = ""
    else:
        services_patch["mediahelp_label"] = label
        services_patch["mediahelp_detail"] = detail

    if native_selected(cur_settings):
        observed = native_status()
        services_patch.update(
            mediahelp=False,
            mediahelp_label="原生订阅",
            mediahelp_detail=observed["reason"] or "可用",
            media_runtime=observed["ready"],
        )

    weekly = WeeklyVM()
    emby_recent = await load_emby_recent_added(app=app, cur_settings=cur_settings, days=7)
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
        weekly = build_weekly_from_recent_items(recent_items)

    return {"services": services_patch, "stats": stats_patch, "weekly": weekly}


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value or default)
    except Exception:
        return default
