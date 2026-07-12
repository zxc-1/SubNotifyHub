from __future__ import annotations

from typing import Any

from core.logging import best_effort_log
from services.pages.view_models import WatchingItemVM, logger


async def _load_emby_watching(*, app: Any, cur_settings: Any) -> list[WatchingItemVM]:  # noqa: C901  # modularity: ignore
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

        users_resp = await http.get(f"{base}/Users", params={"api_key": api_key}, timeout=3.0)
        if int(users_resp.status_code) >= 400:
            return []
        users = users_resp.json() or []
        if not users:
            return []
        user_id = users[0].get("Id") or users[0].get("id")
        if not user_id:
            return []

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
            return []
        payload = resume_resp.json() or {}
        out: list[WatchingItemVM] = []
        for raw in (payload.get("Items") or [])[:2]:
            try:
                series_name = (raw.get("SeriesName") or "").strip()
                name = series_name or (raw.get("Name") or "").strip() or "未知"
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
                season = raw.get("ParentIndexNumber")
                episode = raw.get("IndexNumber")
                ep_label = f"S{season:02d}E{episode:02d}" if isinstance(season, int) and isinstance(episode, int) else ""
                out.append(WatchingItemVM(name=name, progress=max(0, min(100, int(progress or 0))), ep_label=ep_label))
            except Exception:
                logger.warn_once(
                    "⚠️ 已忽略异常并继续执行：watching item 组装发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查 Emby 返回字段。",
                    key="ignored:dashboard_watch_item",
                    site="dashboard_watch_loader._load_emby_watching",
                    exc_info=True,
                )
        return out
    except Exception:
        # Emby 外部连接失败属于预期降级路径；保留 warning 但不输出整段 traceback，
        # 避免仪表盘首屏把可恢复的网络抖动刷成错误堆栈。
        best_effort_log(logger, "获取 Emby 正在观看失败（已降级）", throttle_key="vm_watching", exc_info=False)
        return []


async def load_dashboard_watch_context(*, app: Any, cur_settings: Any, recent_context_task: Any) -> dict[str, Any]:
    recent_context = await recent_context_task
    recent_items = list((recent_context or {}).get("recent_items") or [])
    watching = await _load_emby_watching(app=app, cur_settings=cur_settings)
    if not watching:
        for item in recent_items:
            title = _recent_title(item)
            if title:
                ep_label = str(getattr(item, "episode_label", "") or "").strip()
                watching.append(WatchingItemVM(name=title, progress=0, ep_label=ep_label))
            if len(watching) >= 2:
                break
    while len(watching) < 2:
        watching.append(WatchingItemVM(name="--", progress=0, ep_label=""))
    return {"watching_items": watching[:2]}


def _recent_title(item: Any) -> str:
    try:
        for value in (getattr(item, "display_title", None), getattr(item, "text", None)):
            if isinstance(value, str) and value.strip():
                return value.strip()
    except Exception:
        logger.warn_once(
            "⚠️ 已忽略异常并继续执行：watching fallback 标题读取发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查 recent store 条目字段。",
            key="ignored:dashboard_watch_recent_title",
            site="dashboard_watch_loader._recent_title",
            exc_info=True,
        )
    return ""
