from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Dict, List

from core.suppress import suppress
from core.time_utils import parse_iso_datetime_utc, utc_now


@dataclass
class EmbyConfig:
    base_url: str
    api_key: str

    @property
    def configured(self) -> bool:
        return bool(str(self.base_url or "").strip() and str(self.api_key or "").strip())


class EmbyClient:
    """Minimal Emby client for dashboard usecases.

    Keeps HTTP + parsing details out of route handlers.
    """

    def __init__(self, *, logger: Any):
        self._logger = logger

    async def _http(self):
        from core.http import get_http_client

        return await get_http_client()

    async def first_user_id(self, cfg: EmbyConfig) -> str:
        if not cfg.configured:
            return ""
        try:
            http = await self._http()
            r = await http.get(f"{cfg.base_url}/Users", params={"api_key": cfg.api_key}, timeout=6.0)
            if int(getattr(r, "status_code", 500)) >= 400:
                return ""
            users = r.json() or []
            if not isinstance(users, list) or not users:
                return ""
            uid = users[0].get("Id") if isinstance(users[0], dict) else None
            uid = uid or (users[0].get("id") if isinstance(users[0], dict) else None)
            return str(uid or "").strip()
        except Exception as e:
            # best-effort：依旧返回空，但必须打出可追踪日志，避免静默吞没
            try:
                self._logger.warn_once(
                    "Emby：获取用户列表失败，将降级为未配置（后续统计/最近入库可能为空）。"
                    "建议：检查 EMBY_URL/EMBY_API_KEY、网络连通性，以及 Emby 服务是否可访问。",
                    exc=e,
                    key="emby:first_user_id:exception",
                    url=getattr(cfg, "base_url", ""),
                )
            except Exception as exc:
                suppress(site="emby_client:first_user_id_warn", exc=exc, logger=self._logger, fallback=None)
            return ""

    async def item_counts(self, cfg: EmbyConfig) -> Dict[str, int]:
        if not cfg.configured:
            return {}
        try:
            http = await self._http()
            r = await http.get(f"{cfg.base_url}/Items/Counts", params={"api_key": cfg.api_key}, timeout=8.0)
            if int(getattr(r, "status_code", 500)) >= 400:
                return {}
            raw = r.json() or {}
            out: Dict[str, int] = {}
            if isinstance(raw, dict):
                for k, v in raw.items():
                    try:
                        out[str(k)] = int(v)
                    except Exception:
                        continue
            return out
        except Exception as e:
            try:
                self._logger.warn_once(
                    "Emby：获取媒体计数失败，将降级为空（仪表盘媒体总数可能为 0 或不刷新）。建议：检查 Emby 接口 /Items/Counts 是否可访问。",
                    exc=e,
                    key="emby:item_counts:exception",
                    url=getattr(cfg, "base_url", ""),
                )
            except Exception as exc:
                suppress(site="emby_client:item_counts_warn", exc=exc, logger=self._logger, fallback=None)
            return {}

    def _recent_items_params(self, cfg: EmbyConfig, *, limit: int) -> dict[str, Any]:
        return {
            "SortBy": "DateCreated",
            "SortOrder": "Descending",
            "Limit": int(limit),
            "Fields": "DateCreated,Type,ParentId,SeriesId,SeriesName,SeasonName,ParentIndexNumber,IndexNumber,ProviderIds,ImageTags,SeriesPrimaryImageTag",
            "IncludeItemTypes": "Movie,Episode,Series",
            "Recursive": "true",
            "Filters": "IsNotFolder",
            "api_key": cfg.api_key,
        }

    async def _fetch_recent_items(self, http: Any, url: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        r = await http.get(url, params=params, timeout=12.0)
        if int(getattr(r, "status_code", 500)) >= 400:
            return []
        data = r.json() or {}
        items = data.get("Items") if isinstance(data, dict) else []
        return items if isinstance(items, list) else []

    @staticmethod
    def _filter_recent_items_by_cutoff(items: list[Any], *, days: int) -> List[Dict[str, Any]]:
        cutoff = utc_now().replace(tzinfo=None) - timedelta(days=int(days))
        out: List[Dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            dt = parse_iso_datetime_utc(it.get("DateCreated")) if it.get("DateCreated") else None
            if dt is None:
                continue
            if dt < cutoff:
                break
            out.append(it)
        return out

    async def recent_items(self, cfg: EmbyConfig, *, days: int, limit: int = 2000) -> List[Dict[str, Any]]:
        """Return recent Movie/Episode/Series items created within `days` days."""
        if not cfg.configured:
            return []
        uid = await self.first_user_id(cfg)
        try:
            http = await self._http()
            params = self._recent_items_params(cfg, limit=limit)
            items: list[dict[str, Any]] = []
            if uid:
                items = await self._fetch_recent_items(http, f"{cfg.base_url}/Users/{uid}/Items", params)
            if not items:
                # Some Emby instances expose the first user returned by /Users
                # without library access. The API key can still read the global
                # /Items endpoint, which is the correct dashboard fallback.
                items = await self._fetch_recent_items(http, f"{cfg.base_url}/Items", params)
            return self._filter_recent_items_by_cutoff(items, days=days) if items else []
        except Exception as e:
            try:
                self._logger.warn_once(
                    "Emby：获取最近入库列表失败，将降级为空（本周入库/最近入库可能显示为 0 或旧数据）。"
                    "建议：检查 Emby 用户 Items 接口、DateCreated 字段格式、以及系统时间是否正确。",
                    exc=e,
                    key="emby:recent_items:exception",
                    url=getattr(cfg, "base_url", ""),
                    user_id=uid,
                    days=days,
                    limit=limit,
                )
            except Exception as exc:
                suppress(site="emby_client:recent_items_warn", exc=exc, logger=self._logger, fallback=None)
            return []
