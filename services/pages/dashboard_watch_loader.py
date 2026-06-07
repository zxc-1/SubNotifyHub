from __future__ import annotations

from typing import Any

from core.logging import best_effort_log
from services.pages.view_models import WatchingItemVM, logger


def _emby_settings(cur_settings: Any) -> tuple[str, str]:
    base = str(getattr(cur_settings, "EMBY_BASE_URL", "") or "").rstrip("/")
    api_key = str(getattr(cur_settings, "EMBY_API_KEY", "") or "").strip()
    return base, api_key


def _http_client_from_app(app: Any) -> Any:
    try:
        core_ctx = getattr(app.state, "ctx", None)
        return getattr(core_ctx, "http_client", None) if core_ctx is not None else getattr(app.state, "http_client", None)
    except Exception:
        return None


async def _emby_first_user_id(http: Any, *, base: str, api_key: str) -> str:
    users_resp = await http.get(f"{base}/Users", params={"api_key": api_key}, timeout=3.0)
    if int(users_resp.status_code) >= 400:
        return ""
    users = users_resp.json() or []
    if not users:
        return ""
    return str(users[0].get("Id") or users[0].get("id") or "").strip()


async def _emby_resume_payload(http: Any, *, base: str, api_key: str, user_id: str) -> dict[str, Any]:
    resume_resp = await http.get(
        f"{base}/Users/{user_id}/Items/Resume",
        params={
            "Limit": 2,
            "Fields": "UserData,RunTimeTicks,SeriesName,SeasonName,ProviderIds",
            "api_key": api_key,
        },
        timeout=3.0,
    )
    if int(resume_resp.status_code) >= 400:
        return {}
    payload = resume_resp.json() or {}
    return payload if isinstance(payload, dict) else {}


def _watch_progress(raw: dict[str, Any]) -> int:
    user_data = raw.get("UserData") or {}
    pos = user_data.get("PlaybackPositionTicks")
    run_time = raw.get("RunTimeTicks")
    try:
        progress = int((float(pos) / float(run_time)) * 100) if pos is not None and run_time else None
    except Exception:
        progress = None
    if progress is None:
        try:
            progress = int(float(user_data.get("PlayedPercentage") or 0))
        except Exception:
            progress = 0
    return max(0, min(100, int(progress or 0)))


def _watch_ep_label(raw: dict[str, Any]) -> str:
    season = raw.get("ParentIndexNumber")
    episode = raw.get("IndexNumber")
    if isinstance(season, int) and isinstance(episode, int):
        return f"S{season:02d}E{episode:02d}"
    return ""


def _watching_item_from_raw(raw: dict[str, Any]) -> WatchingItemVM:
    series_name = (raw.get("SeriesName") or "").strip()
    name = series_name or (raw.get("Name") or "").strip() or "未知"
    return WatchingItemVM(name=name, progress=_watch_progress(raw), ep_label=_watch_ep_label(raw))


def _watching_items_from_payload(payload: dict[str, Any]) -> list[WatchingItemVM]:
    out: list[WatchingItemVM] = []
    for raw in (payload.get("Items") or [])[:2]:
        try:
            out.append(_watching_item_from_raw(raw))
        except Exception:
            logger.warn_once(
                "⚠️ 已忽略异常并继续执行：watching item 组装发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查 Emby 返回字段。",
                key="ignored:dashboard_watch_item",
                site="dashboard_watch_loader._load_emby_watching",
                exc_info=True,
            )
    return out


async def _load_emby_watching(*, app: Any, cur_settings: Any) -> list[WatchingItemVM]:
    try:
        base, api_key = _emby_settings(cur_settings)
        if not base or not api_key or app is None:
            return []

        http = _http_client_from_app(app)
        if http is None:
            return []

        user_id = await _emby_first_user_id(http, base=base, api_key=api_key)
        if not user_id:
            return []

        payload = await _emby_resume_payload(http, base=base, api_key=api_key, user_id=user_id)
        return _watching_items_from_payload(payload)
    except Exception:
        best_effort_log(logger, "获取 Emby 正在观看失败（已降级）", throttle_key="vm_watching")
        return []


async def load_dashboard_watch_context(*, app: Any, cur_settings: Any, recent_context_task: Any) -> dict[str, Any]:
    recent_context = await recent_context_task
    recent_items = list((recent_context or {}).get("recent_items") or [])
    watching = await _load_emby_watching(app=app, cur_settings=cur_settings)
    if not watching:
        for item in recent_items:
            title = (getattr(item, "display_title", None) or getattr(item, "text", None) or "").strip()
            if title:
                watching.append(WatchingItemVM(name=title, progress=0, ep_label=""))
            if len(watching) >= 2:
                break
    while len(watching) < 2:
        watching.append(WatchingItemVM(name="--", progress=0, ep_label=""))
    return {"watching_items": watching[:2]}
