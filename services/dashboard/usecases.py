from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from importlib import import_module
from typing import Any, Dict, List, Optional, Set

from core.logging.best_effort import best_effort_log
from core.time_utils import parse_iso_datetime_utc, utc_now
from integrations.emby.client import EmbyClient, EmbyConfig
from ports.settings_provider import get_settings

from .models import DashboardServicesResult


class DashboardUsecase:
    """Dashboard usecases.

    Framework-agnostic (no FastAPI imports) so it can be unit-tested easily.
    """

    def __init__(self, *, logger: Any):
        self._logger = logger
        self._emby = EmbyClient(logger=logger)

    def _degrade(
        self,
        degraded: Set[str],
        component: str,
        message: str,
        *,
        throttle_key: str,
        trace_id: str,
        extra: Optional[dict] = None,
    ) -> None:
        degraded.add(component)
        best_effort_log(
            self._logger,
            message,
            throttle_key=throttle_key,
            extra={"trace_id": trace_id, **(extra or {})},
        )

    def _get_recent_store(self, app: Any) -> Any:
        try:
            ctx = getattr(getattr(app, "state", None), "ctx", None)
            if ctx is not None and getattr(ctx, "recent_store", None) is not None:
                return getattr(ctx, "recent_store", None)
            return getattr(getattr(app, "state", None), "recent_store", None)
        except Exception:
            return None

    def _emby_cfg(self) -> EmbyConfig:
        try:
            s = get_settings()
            base = str(getattr(s, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
            key = str(getattr(s, "EMBY_API_KEY", "") or "").strip()
            return EmbyConfig(base_url=base, api_key=key)
        except Exception:
            return EmbyConfig(base_url="", api_key="")

    async def _refresh_dashboard_health(self, app: Any, degraded: Set[str], trace_id: str) -> None:
        try:
            dashboard_health = import_module("core.services.dashboard_health")
            await dashboard_health.run_once(app)
        except Exception:
            self._degrade(
                degraded,
                "dashboard_health.refresh",
                "Dashboard 服务状态：手动刷新失败（已降级）",
                throttle_key="dashboard_services_refresh",
                trace_id=trace_id,
            )

    def _dashboard_health(self, app: Any, degraded: Set[str], trace_id: str) -> Any:
        try:
            return getattr(getattr(app, "state", None), "dashboard_health", None)
        except Exception:
            self._degrade(
                degraded,
                "dashboard_health.state",
                "读取 Dashboard 健康状态失败（已降级）",
                throttle_key="dashboard_services_state",
                trace_id=trace_id,
            )
            return None

    @staticmethod
    def _service_from_health(services: Any, name: str) -> dict:
        value = services.get(name) if isinstance(services, dict) else None
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _config_only_services(settings: Any) -> tuple[dict, dict, dict, dict]:
        emby_configured = bool(getattr(settings, "EMBY_BASE_URL", "") and getattr(settings, "EMBY_API_KEY", ""))
        tg_configured = bool(getattr(settings, "TG_BOT_TOKEN", ""))
        c115_configured = bool(getattr(settings, "CLOUD115_COOKIE", ""))
        mh_configured = bool(getattr(settings, "MEDIAHELP_BASE", "") or getattr(settings, "MEDIAHELP_BASE_URL", ""))
        return (
            {"configured": emby_configured, "ok": False, "status": "configured"},
            {"configured": tg_configured, "ok": False, "status": "configured"},
            {"configured": c115_configured, "ok": False, "status": "configured"},
            {"configured": mh_configured, "ok": False, "status": "unknown"},
        )

    @staticmethod
    def _service_to_ui(service: dict, *, not_configured_label: str = "未配置") -> dict:
        service = service if isinstance(service, dict) else {}
        configured = bool(service.get("configured"))
        ok = bool(service.get("ok"))
        error = str(service.get("error") or "").strip()
        latency_ms = service.get("latency_ms")
        raw_status = str(service.get("status") or "").strip().lower()
        if not configured:
            return {**service, "status": "offline", "detail": not_configured_label}
        if raw_status == "configured" and not ok:
            return {**service, "status": "warning", "detail": "待检测"}
        if ok and isinstance(latency_ms, (int, float)) and int(latency_ms) > 0:
            return {**service, "status": "online", "detail": f"OK {int(latency_ms)}ms"}
        if ok:
            return {**service, "status": "online", "detail": "OK"}
        if error in ("token_missing", "need_login", "login_required"):
            return {**service, "status": "warning", "detail": "待授权"}
        return {**service, "status": "offline", "detail": error or "离线"}

    @staticmethod
    def _add_degraded_offline_services(degraded: Set[str], services: list[tuple[str, dict]]) -> None:
        for name, ui in services:
            try:
                if bool(ui.get("configured")) and str(ui.get("status")) != "online":
                    degraded.add(name)
            except Exception:
                continue

    async def get_services(
        self,
        *,
        app: Any,
        refresh: bool = False,
        trace_id: str = "",
    ) -> Dict[str, Any]:
        """Return dashboard service connectivity status."""
        degraded: Set[str] = set()
        settings = get_settings()
        if refresh:
            await self._refresh_dashboard_health(app, degraded, trace_id)

        health = self._dashboard_health(app, degraded, trace_id)
        services = (health or {}).get("services", {}) if isinstance(health, dict) else {}
        if services:
            emby = self._service_from_health(services, "emby")
            tg = self._service_from_health(services, "telegram")
            c115 = self._service_from_health(services, "cloud115")
            mh = self._service_from_health(services, "mediahelp")
        else:
            emby, tg, c115, mh = self._config_only_services(settings)

        ui_emby = self._service_to_ui(emby)
        ui_tg = {**self._service_to_ui(tg), "mode": getattr(settings, "TG_BOT_MODE", "polling") or "polling"}
        ui_115 = self._service_to_ui(c115, not_configured_label="未配置")
        ui_mh = self._service_to_ui(mh)
        self._add_degraded_offline_services(degraded, [("emby", ui_emby), ("telegram", ui_tg), ("cloud115", ui_115), ("mediahelp", ui_mh)])

        result = DashboardServicesResult(
            services={"emby": ui_emby, "telegram": ui_tg, "cloud115": ui_115, "mediahelp": ui_mh},
            updated_at=(health or {}).get("updated_at") if isinstance(health, dict) else None,
            partial=bool(degraded),
            degraded_components=sorted(degraded),
        )
        data = asdict(result)
        return {
            "payload": {**data["services"], "updated_at": data.get("updated_at")},
            "partial": result.partial,
            "degraded_components": result.degraded_components,
        }

    async def _emby_dashboard_counts(self, cfg: EmbyConfig, degraded: Set[str], trace_id: str) -> tuple[int, int]:
        media_total = 0
        weekly_additions = 0
        try:
            counts = await self._emby.item_counts(cfg)
            media_total = int(counts.get("MovieCount", 0) or 0) + int(counts.get("SeriesCount", 0) or 0)
        except Exception:
            self._degrade(degraded, "emby.item_counts", "获取 Emby 条目统计失败（已降级）", throttle_key="emby_counts", trace_id=trace_id)
        try:
            weekly_items = await self._emby.recent_items(cfg, days=7)
            weekly_additions = len(weekly_items or [])
        except Exception:
            self._degrade(degraded, "emby.recent_7d", "获取 Emby 最近 7 天添加失败（已降级）", throttle_key="emby_recent_7d", trace_id=trace_id)
        return media_total, weekly_additions

    async def _store_total_count(self, store: Any, degraded: Set[str], trace_id: str) -> int:
        try:
            return int(await store.total_count())
        except Exception:
            self._degrade(degraded, "recent_store.total_count", "读取最近统计总数失败（已降级）", throttle_key="recent_store_total", trace_id=trace_id)
            return 0

    async def _store_weekly_count(self, store: Any, degraded: Set[str], trace_id: str) -> int:
        try:
            items = await store.snapshot()
            cutoff = utc_now().replace(tzinfo=None) - timedelta(days=7)
            count = 0
            for item in items or []:
                try:
                    added_at = getattr(item, "added_at", None) or getattr(item, "timestamp", None)
                    if isinstance(added_at, str):
                        added_at = parse_iso_datetime_utc(added_at)
                    elif isinstance(added_at, datetime) and added_at.tzinfo is not None:
                        added_at = added_at.astimezone(timezone.utc).replace(tzinfo=None)
                    if added_at and added_at > cutoff:
                        count += 1
                except Exception:
                    continue
            return int(count)
        except Exception:
            self._degrade(degraded, "recent_store.weekly", "读取最近 7 天新增失败（已降级）", throttle_key="recent_store_weekly", trace_id=trace_id)
            return 0

    async def _hotlist_stats(self, degraded: Set[str], trace_id: str) -> tuple[int, int]:
        try:
            import asyncio

            from douban_hotlist.store import list_subscriptions

            subs = await asyncio.to_thread(list_subscriptions)
            return len(subs or []), len(set(s.get("list_key") for s in (subs or []) if isinstance(s, dict) and s.get("list_key")))
        except Exception:
            self._degrade(degraded, "hotlist", "读取热榜统计数据失败（已降级）", throttle_key="hotlist_stats", trace_id=trace_id)
            return 0, 0

    async def get_stats(self, *, app: Any, trace_id: str = "") -> Dict[str, Any]:
        """Return dashboard statistics."""
        degraded: Set[str] = set()
        store = self._get_recent_store(app)
        cfg = self._emby_cfg()
        media_total, weekly_additions = await self._emby_dashboard_counts(cfg, degraded, trace_id) if cfg.configured else (0, 0)
        if media_total <= 0 and store is not None:
            media_total = await self._store_total_count(store, degraded, trace_id)
        if weekly_additions <= 0 and store is not None:
            weekly_additions = await self._store_weekly_count(store, degraded, trace_id)
        hotlist_count, active_lists = await self._hotlist_stats(degraded, trace_id)
        return {
            "payload": {
                "media_total": int(media_total),
                "weekly_additions": int(weekly_additions),
                "hotlist_count": int(hotlist_count),
                "active_lists": int(active_lists),
                "pending_count": 0,
            },
            "partial": bool(degraded),
            "degraded_components": sorted(degraded),
        }

    async def get_hotlist_preview(self, *, trace_id: str = "") -> Dict[str, Any]:
        degraded: Set[str] = set()
        subscriptions: List[Dict[str, Any]] = []
        total_count = 0
        try:
            import asyncio

            from douban_hotlist.store import list_subscriptions

            subs = await asyncio.to_thread(list_subscriptions)

            list_counts: Dict[str, Dict[str, Any]] = {}
            for sub in subs or []:
                if not isinstance(sub, dict):
                    continue
                list_key = sub.get("list_key", "unknown")
                list_name = sub.get("list_name", list_key)
                if list_key not in list_counts:
                    list_counts[list_key] = {"list_key": list_key, "list_name": list_name, "item_count": 0}
                list_counts[list_key]["item_count"] += 1

            sorted_lists = sorted(list_counts.values(), key=lambda x: x["item_count"], reverse=True)
            total_count = len(sorted_lists)
            subscriptions = sorted_lists[:3]
        except Exception:
            self._degrade(
                degraded,
                "hotlist.preview",
                "读取热榜数据失败（已降级）",
                throttle_key="hotlist_preview",
                trace_id=trace_id,
            )

        return {
            "payload": {"subscriptions": subscriptions, "total_count": total_count},
            "partial": bool(degraded),
            "degraded_components": sorted(degraded),
        }

    @staticmethod
    def _empty_chart(days: int) -> tuple[List[str], List[int]]:
        today = datetime.now(timezone.utc).date()
        labels: List[str] = []
        values: List[int] = []
        for index in range(days - 1, -1, -1):
            day = today - timedelta(days=index)
            labels.append(day.strftime("%m/%d"))
            values.append(0)
        return labels, values

    @staticmethod
    def _increment_chart_value(values: List[int], *, item_date: Any, days: int) -> None:
        today = datetime.now(timezone.utc).date()
        days_ago = (today - item_date).days
        if 0 <= days_ago < days:
            values[days - 1 - days_ago] += 1

    async def _fill_chart_from_emby(self, values: List[int], cfg: EmbyConfig, *, days: int, degraded: Set[str], trace_id: str) -> None:
        try:
            items = await self._emby.recent_items(cfg, days=days)
            for item in items or []:
                try:
                    raw_date = item.get("DateCreated")
                    if not raw_date:
                        continue
                    parsed = parse_iso_datetime_utc(raw_date)
                    parsed = parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
                    self._increment_chart_value(values, item_date=parsed.date(), days=days)
                except Exception:
                    continue
        except Exception:
            self._degrade(degraded, "emby.chart", "读取 Emby 趋势图数据失败（已忽略）", throttle_key="emby_chart", trace_id=trace_id)

    async def _fill_chart_from_store(self, values: List[int], store: Any, *, days: int, degraded: Set[str], trace_id: str) -> None:
        try:
            items = await store.snapshot()
            cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
            for item in items or []:
                try:
                    added_at = getattr(item, "added_at", None) or getattr(item, "timestamp", None)
                    if isinstance(added_at, str):
                        added_at = parse_iso_datetime_utc(added_at)
                    elif isinstance(added_at, datetime) and added_at.tzinfo is not None:
                        added_at = added_at.astimezone(timezone.utc).replace(tzinfo=None)
                    if added_at and added_at > cutoff:
                        self._increment_chart_value(values, item_date=added_at.date(), days=days)
                except Exception:
                    continue
        except Exception:
            self._degrade(degraded, "recent_store.chart", "读取趋势图数据失败（已忽略）", throttle_key="store_chart", trace_id=trace_id)

    async def get_chart(self, *, app: Any, time_range: str, trace_id: str = "") -> Dict[str, Any]:
        """Return addition trend chart for week/month."""
        if time_range not in ("week", "month"):
            return {"error": {"code": "INVALID_RANGE", "message": "Range must be 'week' or 'month'"}}

        days = 7 if time_range == "week" else 30
        labels, values = self._empty_chart(days)
        degraded: Set[str] = set()
        cfg = self._emby_cfg()
        if cfg.configured:
            await self._fill_chart_from_emby(values, cfg, days=days, degraded=degraded, trace_id=trace_id)

        store = self._get_recent_store(app)
        if sum(values) == 0 and store is not None:
            await self._fill_chart_from_store(values, store, days=days, degraded=degraded, trace_id=trace_id)

        return {
            "payload": {"labels": labels, "values": values, "range": time_range, "total": int(sum(values))},
            "partial": bool(degraded),
            "degraded_components": sorted(degraded),
        }


def get_dashboard_usecase(*, logger: Any) -> DashboardUsecase:
    return DashboardUsecase(logger=logger)
