from __future__ import annotations

import asyncio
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

        auth_headers = {"X-Emby-Token": api_key}
        users_resp = await http.get(f"{base}/Users", headers=auth_headers, timeout=3.0)
        if int(users_resp.status_code) >= 400:
            return []
        users = users_resp.json() or []
        if not users:
            return []

        async def _load_user(user_id: str) -> list[WatchingItemVM]:
            resume_resp = await http.get(
                f"{base}/Users/{user_id}/Items/Resume",
                params={
                    "Limit": 2,
                    "Fields": "UserData,RunTimeTicks,SeriesName,SeasonName,ProviderIds",
                    "MediaTypes": "Video",
                    "Recursive": "true",
                    "EnableTotalRecordCount": "false",
                },
                headers=auth_headers,
                timeout=3.0,
            )
            if int(resume_resp.status_code) >= 400:
                return []
            payload = resume_resp.json() or {}
            loaded: list[WatchingItemVM] = []
            for raw in (payload.get("Items") or [])[:2]:
                try:
                    series_name = (raw.get("SeriesName") or "").strip()
                    name = series_name or (raw.get("Name") or "").strip() or "未知"
                    user_data = raw.get("UserData") or {}
                    pos = user_data.get("PlaybackPositionTicks")
                    run_time = raw.get("RunTimeTicks")
                    try:
                        progress = int((float(pos) / float(run_time)) * 100) if pos is not None and run_time else None
                    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
                        progress = None
                    if progress is None:
                        try:
                            progress = int(float(user_data.get("PlayedPercentage") or 0))
                        except (TypeError, ValueError, OverflowError):
                            progress = 0
                    season = raw.get("ParentIndexNumber")
                    episode = raw.get("IndexNumber")
                    ep_label = f"S{season:02d}E{episode:02d}" if isinstance(season, int) and isinstance(episode, int) else ""
                    loaded.append(WatchingItemVM(name=name, progress=max(0, min(100, int(progress or 0))), ep_label=ep_label))
                except (AttributeError, TypeError, ValueError, OverflowError):
                    logger.warn_once(
                        "⚠️ 已忽略异常并继续执行：watching item 组装发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查 Emby 返回字段。",
                        key="ignored:dashboard_watch_item",
                        site="dashboard_watch_loader._load_emby_watching",
                        exc_info=True,
                    )
            return loaded

        user_ids = [str(user.get("Id") or user.get("id") or "").strip() for user in users if isinstance(user, dict)]
        user_ids = [user_id for user_id in user_ids if user_id]
        results = await asyncio.gather(*[_load_user(user_id) for user_id in user_ids], return_exceptions=True)
        out: list[WatchingItemVM] = []
        for result in results:
            if isinstance(result, Exception):
                best_effort_log(logger, "获取 Emby 用户正在观看失败（已跳过该用户）", throttle_key="vm_watching_user", exc_info=False)
                continue
            for item in result:
                out.append(item)
                if len(out) >= 2:
                    return out
        return out
    except Exception:
        # Emby 外部连接失败属于预期降级路径；保留 warning 但不输出整段 traceback，
        # 避免仪表盘首屏把可恢复的网络抖动刷成错误堆栈。
        best_effort_log(logger, "获取 Emby 正在观看失败（已降级）", throttle_key="vm_watching", exc_info=False)
        return []


async def load_dashboard_watch_context(*, app: Any, cur_settings: Any, recent_context_task: Any) -> dict[str, Any]:
    await recent_context_task
    watching = await _load_emby_watching(app=app, cur_settings=cur_settings)
    return {"watching_items": watching[:2]}
