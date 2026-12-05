from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from importlib import import_module
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Set

from application.usecases.subscription_entrypoints import native_selected, native_status
from core.logging.best_effort import best_effort_log
from core.time_utils import parse_iso_datetime_utc, utc_now
from integrations.emby.client import EmbyClient, EmbyConfig
from ports.settings_provider import get_settings

from .models import DashboardServicesResult


def _empty_settings() -> SimpleNamespace:
    return SimpleNamespace(
        EMBY_BASE_URL="",
        EMBY_API_KEY="",
        TG_BOT_TOKEN="",
        CLOUD115_COOKIE="",
        MEDIAHELP_BASE="",
        MEDIAHELP_BASE_URL="",
        TG_BOT_MODE="polling",
    )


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

    async def get_services(  # noqa: C901  # modularity: ignore
        self,
        *,
        app: Any,
        refresh: bool = False,
        trace_id: str = "",
    ) -> Dict[str, Any]:
        """Return dashboard service connectivity status.

        Mirrors the previous /api/dashboard/services behavior but lives in the
        service layer so routes can stay thin.
        """

        degraded: Set[str] = set()
        try:
            s = get_settings()
        except Exception:
            self._degrade(
                degraded,
                "settings",
                "读取 Dashboard 配置失败（已降级）",
                throttle_key="dashboard_services_settings",
                trace_id=trace_id,
            )
            s = _empty_settings()

        if refresh:
            try:
                _dh = import_module("core.services.dashboard_health")

                await _dh.run_once(app, emit_ws=False)
            except Exception:
                self._degrade(
                    degraded,
                    "dashboard_health.refresh",
                    "Dashboard 服务状态：手动刷新失败（已降级）",
                    throttle_key="dashboard_services_refresh",
                    trace_id=trace_id,
                )

        health = None
        try:
            health = getattr(getattr(app, "state", None), "dashboard_health", None)
        except Exception:
            self._degrade(
                degraded,
                "dashboard_health.state",
                "读取 Dashboard 健康状态失败（已降级）",
                throttle_key="dashboard_services_state",
                trace_id=trace_id,
            )
            health = None

        sv = (health or {}).get("services", {}) if isinstance(health, dict) else {}

        def _svc(name: str) -> dict:
            v = sv.get(name) if isinstance(sv, dict) else None
            return v if isinstance(v, dict) else {}

        emby = _svc("emby")
        tg = _svc("telegram")
        c115 = _svc("cloud115")
        mh = _svc("mediahelp")

        if not sv:
            # Fallback: config-only (keeps UI usable even if health service not running yet)
            emby_configured = bool(str(getattr(s, "EMBY_BASE_URL", "") or "").strip() and str(getattr(s, "EMBY_API_KEY", "") or "").strip())
            tg_configured = bool(str(getattr(s, "TG_BOT_TOKEN", "") or "").strip())
            c115_configured = bool(str(getattr(s, "CLOUD115_COOKIE", "") or "").strip())
            mh_configured = bool(str(getattr(s, "MEDIAHELP_BASE", "") or "").strip() or str(getattr(s, "MEDIAHELP_BASE_URL", "") or "").strip())

            emby = {"configured": emby_configured, "ok": False, "status": "unknown"}
            tg = {"configured": tg_configured, "ok": False, "status": "unknown"}
            c115 = {"configured": c115_configured, "ok": False, "status": "unknown"}
            mh = {"configured": mh_configured, "ok": False, "status": "unknown"}

        tg_mode = getattr(s, "TG_BOT_MODE", "polling") or "polling"

        def _to_ui(service: dict, *, not_configured_label: str = "未配置") -> dict:
            if not isinstance(service, dict):
                service = {}
            configured = bool(service.get("configured"))
            ok = bool(service.get("ok"))
            error = str(service.get("error") or "").strip()
            latency_ms = service.get("latency_ms")
            if not configured:
                return {**service, "status": "offline", "detail": not_configured_label}
            if ok:
                if isinstance(latency_ms, (int, float)) and int(latency_ms) > 0:
                    return {**service, "status": "online", "detail": f"OK {int(latency_ms)}ms"}
                return {**service, "status": "online", "detail": "OK"}
            if str(service.get("status") or "") == "unknown":
                return {**service, "status": "warning", "detail": "待检测"}
            if error in ("token_missing", "need_login", "login_required"):
                return {**service, "status": "warning", "detail": "待授权"}
            return {**service, "status": "offline", "detail": error or "离线"}

        ui_emby = _to_ui(emby)
        ui_tg = {**_to_ui(tg), "mode": tg_mode}
        ui_115 = _to_ui(c115, not_configured_label="未配置")
        selected_native = native_selected(s)
        ui_mh = _to_ui({} if selected_native else mh)
        services = {"emby": ui_emby, "telegram": ui_tg, "cloud115": ui_115, "mediahelp": ui_mh}
        if selected_native:
            observed = native_status()
            services["media_runtime"] = _to_ui(
                {
                    "configured": True,
                    "ok": observed["ready"],
                    "error": observed["reason"],
                    "backend_instance_id": observed["backend_instance_id"],
                }
            )

        # Degrade if configured but offline/unknown
        for name, ui in services.items():
            try:
                if bool(ui.get("configured")) and str(ui.get("status")) != "online":
                    degraded.add(name)
            except Exception:
                continue

        result = DashboardServicesResult(
            services=services,
            updated_at=(health or {}).get("updated_at") if isinstance(health, dict) else None,
            partial=bool(degraded),
            degraded_components=sorted(degraded),
        )

        d = asdict(result)
        out = {**d["services"], "updated_at": d.get("updated_at")}
        return {"payload": out, "partial": result.partial, "degraded_components": result.degraded_components}

    async def get_stats(self, *, app: Any, trace_id: str = "") -> Dict[str, Any]:  # noqa: C901  # modularity: ignore
        """Return dashboard statistics."""
        degraded: Set[str] = set()
        store = self._get_recent_store(app)

        media_total = 0
        weekly_additions = 0
        weekly_breakdown = {"movie": 0, "series": 0, "other": 0, "total": 0}

        cfg = self._emby_cfg()
        if cfg.configured:
            try:
                counts = await self._emby.item_counts(cfg)
                media_total = int(counts.get("MovieCount", 0) or 0) + int(counts.get("SeriesCount", 0) or 0)
            except Exception:
                self._degrade(
                    degraded,
                    "emby.item_counts",
                    "获取 Emby 条目统计失败（已降级）",
                    throttle_key="emby_counts",
                    trace_id=trace_id,
                )
            try:
                weekly_items = await self._emby.recent_items(cfg, days=7)
                weekly_additions = len(weekly_items or [])
                for item in weekly_items or []:
                    media_type = ""
                    if isinstance(item, dict):
                        media_type = str(item.get("Type") or item.get("type") or "").lower()
                    if media_type == "movie":
                        weekly_breakdown["movie"] += 1
                    elif media_type in {"episode", "series"}:
                        weekly_breakdown["series"] += 1
                    else:
                        weekly_breakdown["other"] += 1
                weekly_breakdown["total"] = int(sum(weekly_breakdown[k] for k in ("movie", "series", "other")))
            except Exception:
                self._degrade(
                    degraded,
                    "emby.recent_7d",
                    "获取 Emby 最近 7 天添加失败（已降级）",
                    throttle_key="emby_recent_7d",
                    trace_id=trace_id,
                )

        if media_total <= 0 and store is not None:
            try:
                media_total = int(await store.total_count())
            except Exception:
                self._degrade(
                    degraded,
                    "recent_store.total_count",
                    "读取最近统计总数失败（已降级）",
                    throttle_key="recent_store_total",
                    trace_id=trace_id,
                )

        if weekly_additions <= 0 and store is not None:
            try:
                items = await store.snapshot()
                cutoff = utc_now() - timedelta(days=7)
                c = 0
                for item in items or []:
                    try:
                        added_at = getattr(item, "added_at", None) or getattr(item, "timestamp", None)
                        if isinstance(added_at, str):
                            added_at = parse_iso_datetime_utc(added_at)
                        if isinstance(added_at, datetime):
                            if added_at.tzinfo is None:
                                added_at = added_at.replace(tzinfo=timezone.utc)
                            else:
                                added_at = added_at.astimezone(timezone.utc)
                        if added_at and added_at > cutoff:
                            c += 1
                            media_type = str(getattr(item, "media_type", "") or getattr(item, "Type", "") or "").lower()
                            if media_type == "movie":
                                weekly_breakdown["movie"] += 1
                            elif media_type in {"episode", "series"}:
                                weekly_breakdown["series"] += 1
                            else:
                                weekly_breakdown["other"] += 1
                    except Exception:
                        continue
                weekly_additions = int(c)
                weekly_breakdown["total"] = int(sum(weekly_breakdown[k] for k in ("movie", "series", "other")))
            except Exception:
                self._degrade(
                    degraded,
                    "recent_store.weekly",
                    "读取最近 7 天新增失败（已降级）",
                    throttle_key="recent_store_weekly",
                    trace_id=trace_id,
                )

        hotlist_count = 0
        active_lists = 0
        try:
            import asyncio

            from douban_hotlist.store import list_subscriptions

            subs = await asyncio.to_thread(list_subscriptions)
            hotlist_count = len(subs or [])
            active_lists = len(set(s.get("list_key") for s in (subs or []) if isinstance(s, dict) and s.get("list_key")))
        except Exception:
            self._degrade(degraded, "hotlist", "读取热榜统计数据失败（已降级）", throttle_key="hotlist_stats", trace_id=trace_id)

        pending_count = 0

        payload = {
            "media_total": int(media_total),
            "weekly_additions": int(weekly_additions),
            "hotlist_count": int(hotlist_count),
            "active_lists": int(active_lists),
            "pending_count": int(pending_count),
        }
        if int(weekly_breakdown.get("total") or 0) > 0:
            payload["weekly_breakdown"] = weekly_breakdown

        return {
            "payload": payload,
            "partial": bool(degraded),
            "degraded_components": sorted(degraded),
        }

    async def get_hotlist_preview(self, *, trace_id: str = "") -> Dict[str, Any]:
        degraded: Set[str] = set()
        subscriptions: List[Dict[str, Any]] = []
        total_count = 0
        try:
            import asyncio

            from douban_hotlist.builtins import get_builtin_title
            from douban_hotlist.store import list_subscriptions
            from douban_hotlist.utils import extract_list_key

            subs = await asyncio.to_thread(list_subscriptions)

            list_counts: Dict[str, Dict[str, Any]] = {}
            for sub in subs or []:
                if not isinstance(sub, dict):
                    continue
                raw_key = str(sub.get("list_key", "unknown") or "unknown").strip()
                list_key = extract_list_key(raw_key) or raw_key
                explicit_name = str(sub.get("list_name") or "").strip()
                if explicit_name.startswith(("http://", "https://")) or explicit_name.startswith("Douban Hotlist "):
                    explicit_name = ""
                list_name = explicit_name or get_builtin_title(list_key) or list_key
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

    async def get_chart(self, *, app: Any, time_range: str, trace_id: str = "") -> Dict[str, Any]:  # noqa: C901  # modularity: ignore
        """Return addition trend chart for week/month."""
        if time_range not in ("week", "month"):
            return {"error": {"code": "INVALID_RANGE", "message": "Range must be 'week' or 'month'"}}

        days = 7 if time_range == "week" else 30
        store = self._get_recent_store(app)
        degraded: Set[str] = set()

        today = datetime.now(timezone.utc).date()
        labels: List[str] = []
        values: List[int] = []
        for i in range(days - 1, -1, -1):
            d = today - timedelta(days=i)
            labels.append(d.strftime("%m/%d"))
            values.append(0)

        cfg = self._emby_cfg()
        if cfg.configured:
            try:
                items = await self._emby.recent_items(cfg, days=days)
                for it in items or []:
                    try:
                        dc = it.get("DateCreated")
                        if not dc:
                            continue
                        dt = parse_iso_datetime_utc(dc)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        else:
                            dt = dt.astimezone(timezone.utc)
                        item_date = dt.date()
                        days_ago = (today - item_date).days
                        if 0 <= days_ago < days:
                            values[days - 1 - days_ago] += 1
                    except Exception:
                        continue
            except Exception:
                self._degrade(
                    degraded,
                    "emby.chart",
                    "读取 Emby 趋势图数据失败（已忽略）",
                    throttle_key="emby_chart",
                    trace_id=trace_id,
                )

        if sum(values) == 0 and store is not None:
            try:
                items = await store.snapshot()
                cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
                for item in items or []:
                    try:
                        added_at = getattr(item, "added_at", None) or getattr(item, "timestamp", None)
                        if isinstance(added_at, str):
                            added_at = parse_iso_datetime_utc(added_at)
                        if isinstance(added_at, datetime) and added_at.tzinfo is not None:
                            added_at = added_at.astimezone(timezone.utc).replace(tzinfo=None)
                        if added_at and added_at > cutoff:
                            item_date = added_at.date()
                            days_ago = (today - item_date).days
                            if 0 <= days_ago < days:
                                values[days - 1 - days_ago] += 1
                    except Exception:
                        continue
            except Exception:
                self._degrade(
                    degraded,
                    "recent_store.chart",
                    "读取趋势图数据失败（已忽略）",
                    throttle_key="store_chart",
                    trace_id=trace_id,
                )

        return {
            "payload": {"labels": labels, "values": values, "range": time_range, "total": int(sum(values))},
            "partial": bool(degraded),
            "degraded_components": sorted(degraded),
        }


def get_dashboard_usecase(*, logger: Any) -> DashboardUsecase:
    return DashboardUsecase(logger=logger)
