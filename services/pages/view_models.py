"""Admin UI view-models and dashboard context builder.

The dashboard template (dashboard.html) expects several objects to always exist
in the render context (notably `services`, `stats`, and `weekly`). If any are
missing, Jinja2 will raise `UndefinedError` and the admin page will 500.

This module makes the template context a contract:
- View-model dataclasses provide safe defaults.
- A single async builder is used by routes so both authenticated and
  unauthenticated paths always provide the same shape.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from core.logging import best_effort_log, get_biz_logger_adapter
from core.time_utils import parse_iso_datetime_utc

logger = get_biz_logger_adapter("emby_notifier.admin")

# ---------- Home dashboard (Overview) view-models ----------


@dataclass
class FeaturedPickVM:
    """ "今日精选"（首页右侧）"""

    name: str = ""
    desc: str = ""


@dataclass
class UpcomingItemVM:
    """ "即将更新"条目"""

    name: str = ""
    time_label: str = ""
    is_today: bool = False


@dataclass
class WatchingItemVM:
    """ "正在追剧"条目"""

    name: str = ""
    progress: int = 0  # 0-100
    ep_label: str = ""


@dataclass
class PushLogItemVM:
    """推送记录条目"""

    text: str = ""
    ago: str = ""


DEFAULT_POSTERS: List[str] = [
    # Same set as static/js/dashboard-api.js (w342)
    "https://image.tmdb.org/t/p/w342/8b8R8l88Qje9dn9OE8PY05Nxl1X.jpg",
    "https://image.tmdb.org/t/p/w342/qhb1qOilapbapxWQn9jtRCMwXJF.jpg",
    "https://image.tmdb.org/t/p/w342/mBaXZ95R2OxueZhvQbcEWy2DqyO.jpg",
    "https://image.tmdb.org/t/p/w342/vZloFAK7NmvMGKE7VkF5UHaz0I.jpg",
    "https://image.tmdb.org/t/p/w342/ncKCQVXgk4BcQV6XbvesgZ2zLvZ.jpg",
    "https://image.tmdb.org/t/p/w342/lkgNfnbLRGweoEJbKeTsIhSRo4E.jpg",
    "https://image.tmdb.org/t/p/w342/cSf0pdLiLOFvaJRgVTgkXGHKWaA.jpg",
    "https://image.tmdb.org/t/p/w342/zb0j31D0bYCu2uLZbBG1C3sQi5f.jpg",
    "https://image.tmdb.org/t/p/w342/A4j8S6moJS2zNtRR8oWF08gRnL5.jpg",
    "https://image.tmdb.org/t/p/w342/t6HIqrRAclMCA60NsSmeqe9RmNV.jpg",
    "https://image.tmdb.org/t/p/w342/gPbM0MK8CP8A174rmUwGsADNYKD.jpg",
    "https://image.tmdb.org/t/p/w342/vpnVM9B6NMmQpWeZvzLvDESb2QY.jpg",
]

HOMEPAGE_PROVIDER_TIMEOUT_SEC = 1.8


def _normalize_title(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, dict):
        for k in ("name", "title", "name_cn", "original_name", "original_title"):
            v = raw.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return ""


async def _safe_await(coro: Any, *, timeout_sec: float, default: Any) -> Any:
    try:
        return await asyncio.wait_for(coro, timeout=timeout_sec)
    except Exception:
        return default


async def _fetch_douban_trending(http: Any) -> Dict[str, Any]:
    try:
        resp = await http.get(
            "https://movie.douban.com/j/search_subjects",
            params={"type": "tv", "tag": "热门", "page_limit": 8, "page_start": 0},
            timeout=HOMEPAGE_PROVIDER_TIMEOUT_SEC,
        )
        if int(getattr(resp, "status_code", 0) or 0) >= 400:
            return {}
        data = resp.json() or {}
        items = data.get("subjects") or []
        if not isinstance(items, list):
            return {}
        normalized: List[Dict[str, str]] = []
        for item in items[:8]:
            if not isinstance(item, dict):
                continue
            name = _normalize_title(item)
            if not name:
                continue
            normalized.append(
                {
                    "name": name,
                    "overview": str(item.get("rate") or "豆瓣热榜")[:120],
                }
            )
        return {"results": normalized}
    except Exception:
        return {}


async def _fetch_imdb_trending(http: Any) -> Dict[str, Any]:
    try:
        # Lightweight unofficial endpoint used by IMDb web suggestions.
        resp = await http.get(
            "https://v2.sg.media-imdb.com/suggestion/h/hot.json",
            timeout=HOMEPAGE_PROVIDER_TIMEOUT_SEC,
        )
        if int(getattr(resp, "status_code", 0) or 0) >= 400:
            return {}
        data = resp.json() or {}
        items = data.get("d") or []
        if not isinstance(items, list):
            return {}
        normalized: List[Dict[str, str]] = []
        for item in items[:8]:
            if not isinstance(item, dict):
                continue
            name = _normalize_title(item)
            if not name:
                continue
            normalized.append(
                {
                    "name": name,
                    "overview": str(item.get("s") or "IMDb 热门")[:120],
                }
            )
        return {"results": normalized}
    except Exception:
        return {}


async def _fetch_bangumi_calendar(http: Any) -> Dict[str, Any]:
    try:
        resp = await http.get("https://api.bgm.tv/calendar", timeout=HOMEPAGE_PROVIDER_TIMEOUT_SEC)
        if int(getattr(resp, "status_code", 0) or 0) >= 400:
            return {}
        payload = resp.json() or []
        if not isinstance(payload, list):
            return {}
        out: List[Dict[str, str]] = []
        for day in payload:
            if not isinstance(day, dict):
                continue
            day_items = day.get("items") or []
            if not isinstance(day_items, list):
                continue
            for item in day_items[:3]:
                if not isinstance(item, dict):
                    continue
                name = _normalize_title(item)
                if not name:
                    continue
                out.append({"name": name, "overview": "Bangumi 新番日历"})
                if len(out) >= 8:
                    return {"results": out}
        return {"results": out}
    except Exception:
        return {}


def _fill_posters(urls: List[str], target: int = 24) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for raw in urls or []:
        u = str(raw or "").strip()
        if not u or u in seen:
            continue
        seen.add(u)
        out.append(u)

    i = 0
    while len(out) < target:
        poster = DEFAULT_POSTERS[i % len(DEFAULT_POSTERS)]
        i += 1
        if poster in seen:
            continue
        seen.add(poster)
        out.append(poster)

    if len(out) < target:
        j = 0
        while len(out) < target and out:
            out.append(out[j % len(out)])
            j += 1

    return out[:target]


def _ago_label(dt: datetime) -> str:
    try:
        now = datetime.now(timezone.utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        sec = int((now - dt).total_seconds())
        if sec < 60:
            return "刚刚"
        if sec < 3600:
            return f"{sec // 60}分钟前"
        if sec < 86400:
            return f"{sec // 3600}小时前"
        return f"{sec // 86400}天前"
    except Exception:
        best_effort_log(logger, "格式化时间失败（已降级）", throttle_key="vm_time_fmt")
        return "--"


@dataclass
class ServicesVM:
    # Backward-compatible booleans used by dashboard.html for CSS classes.
    emby: bool = False
    telegram: bool = False
    telegram_mode: str = "Polling"
    mediahelp: bool = False
    cloud115: bool = False

    # Human-readable status lines shown on dashboard (real connectivity).
    emby_label: str = "未配置"
    emby_detail: str = ""

    telegram_label: str = "未配置"
    telegram_detail: str = ""

    cloud115_label: str = "未配置"
    cloud115_detail: str = ""

    mediahelp_label: str = "未配置"
    mediahelp_detail: str = ""


@dataclass
class StatsVM:
    recent_count: int = 0
    recent_change: str = ""
    hotlist_count: int = 0
    active_lists: int = 0
    pending_count: int = 0
    cloud_status: str = "未配置"
    cloud_detail: str = ""


@dataclass
class WeeklyVM:
    movie: int = 0
    series: int = 0
    other: int = 0
    total: int = 0


@dataclass
class DashboardContext:
    services: ServicesVM = field(default_factory=ServicesVM)
    stats: StatsVM = field(default_factory=StatsVM)
    weekly: WeeklyVM = field(default_factory=WeeklyVM)

    # Home panels (non-critical; safe defaults prevent template 500)
    featured_pick: FeaturedPickVM = field(default_factory=FeaturedPickVM)
    upcoming_items: List[UpcomingItemVM] = field(default_factory=list)
    watching_items: List[WatchingItemVM] = field(default_factory=list)
    push_items: List[PushLogItemVM] = field(default_factory=list)
    poster_wall_urls: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        # Jinja likes plain dicts.
        return {
            "services": asdict(self.services),
            "stats": asdict(self.stats),
            "weekly": asdict(self.weekly),
            "featured_pick": asdict(self.featured_pick),
            "upcoming_items": [asdict(x) for x in (self.upcoming_items or [])],
            "watching_items": [asdict(x) for x in (self.watching_items or [])],
            "push_items": [asdict(x) for x in (self.push_items or [])],
            "poster_wall_urls": list(self.poster_wall_urls or []),
        }


async def build_dashboard_context(
    *,
    is_authed: bool,
    app: Optional[Any] = None,
    cur_settings: Optional[Any] = None,
    store: Optional[Any] = None,
    runtime_mediahelp: Optional[Dict[str, Any]] = None,
    recent_total: int = 0,
) -> DashboardContext:
    """Build the dashboard data model.

    Contract: always return a fully-populated DashboardContext with safe defaults.

    For unauthenticated users we intentionally avoid reading runtime state.
    """

    ctx = DashboardContext()

    # Prefer live healthcheck results (populated by core.services.DashboardHealthService).
    health = None
    try:
        if app is not None:
            health = getattr(app.state, "dashboard_health", None)
    except Exception:
        health = None

    def _label(service: str, *, configured: bool, ok: bool, latency_ms: int = 0, err: str = "") -> tuple[str, str]:
        """Return (label, detail) for dashboard cards."""
        if not configured:
            return "未配置", ""
        if ok:
            if latency_ms:
                return f"OK {int(latency_ms)}ms", ""
            return "OK", ""
        e = str(err or "").strip()
        if e.startswith("http_"):
            e = e.replace("http_", "HTTP ")
        if e == "unauthorized":
            e = "未授权/过期"
        if e == "no_response":
            e = "无响应"
        if e == "token_missing":
            e = "待刷新"
        if len(e) > 20:
            e = e[:20] + "…"
        return f"FAIL: {e}" if e else "FAIL", str(err or "")

    # Even unauthenticated views can show 0 safely.
    try:
        ctx.stats.recent_count = int(recent_total or 0)
    except Exception:
        ctx.stats.recent_count = 0

    if not is_authed:
        return ctx

    # ---------- Home panels: real data sources (best-effort, never break render) ----------
    recent_items: List[Any] = []
    if store is not None:
        try:
            # Use snapshot() for simplicity (store implementations vary). Keep it small.
            items = await store.snapshot()
            recent_items = list(items or [])[:50]
        except Exception:
            recent_items = []

    # Poster wall: prefer recent posters, fill to 24.
    try:
        poster_urls: List[str] = []
        for it in recent_items:
            try:
                u = getattr(it, "poster_url", None) or getattr(it, "web_cover_url", None) or getattr(it, "cover_url", None)
                if u:
                    poster_urls.append(str(u))
            except Exception:
                logger.detail("ignored exception in _label", exc_info=True)
                continue
        ctx.poster_wall_urls = _fill_posters(poster_urls, 24)
    except Exception:
        ctx.poster_wall_urls = _fill_posters([], 24)

    # Push log: show latest 3 as "入库" messages.
    try:
        push: List[PushLogItemVM] = []
        for it in recent_items[:10]:
            try:
                title = (getattr(it, "display_title", None) or getattr(it, "text", None) or "").strip()
                if not title:
                    continue
                dt = getattr(it, "added_at", None)
                if isinstance(dt, str):
                    dt = parse_iso_datetime_utc(dt)
                if isinstance(dt, datetime):
                    ago = _ago_label(dt)
                else:
                    ago = "--"
                push.append(PushLogItemVM(text=f"入库：{title}", ago=ago))
            except Exception:
                logger.detail("ignored exception in _label", exc_info=True)
                continue
        # Ensure exactly 3 rows for the mini panel.
        while len(push) < 3:
            push.append(PushLogItemVM(text="--", ago="--"))
        ctx.push_items = push[:3]
    except Exception:
        ctx.push_items = [PushLogItemVM(text="--", ago="--") for _ in range(3)]

    # Watching: query Emby "Resume" items if possible.
    async def _load_emby_watching() -> List[WatchingItemVM]:
        try:
            base = str(getattr(cur_settings, "EMBY_BASE_URL", "") or "").rstrip("/")
            api_key = str(getattr(cur_settings, "EMBY_API_KEY", "") or "").strip()
            if not base or not api_key or app is None:
                return []

            http = None
            try:
                core_ctx = getattr(app.state, "ctx", None)
                http = getattr(core_ctx, "http_client", None) if core_ctx is not None else getattr(app.state, "http_client", None)
            except Exception:
                http = None
            if http is None:
                return []

            # Pick first user.
            uresp = await http.get(f"{base}/Users", params={"api_key": api_key}, timeout=3.0)
            if int(uresp.status_code) >= 400:
                return []
            users = uresp.json() or []
            if not users:
                return []
            uid = users[0].get("Id") or users[0].get("id")
            if not uid:
                return []

            rresp = await http.get(
                f"{base}/Users/{uid}/Items/Resume",
                params={
                    "Limit": 2,
                    "Fields": "UserData,RunTimeTicks,SeriesName,SeasonName,ProviderIds",
                    "api_key": api_key,
                },
                timeout=3.0,
            )
            if int(rresp.status_code) >= 400:
                return []
            data = rresp.json() or {}
            items = data.get("Items") or []
            out: List[WatchingItemVM] = []
            for raw in items[:2]:
                try:
                    series_name = (raw.get("SeriesName") or "").strip()
                    name = series_name or (raw.get("Name") or "").strip() or "未知"
                    ud = raw.get("UserData") or {}
                    pos = ud.get("PlaybackPositionTicks")
                    rt = raw.get("RunTimeTicks")
                    pct = None
                    try:
                        if pos is not None and rt:
                            pct = int((float(pos) / float(rt)) * 100)
                    except Exception:
                        pct = None
                    if pct is None:
                        try:
                            pct = int(float(ud.get("PlayedPercentage") or 0))
                        except Exception:
                            pct = 0
                    pct = max(0, min(100, int(pct or 0)))

                    s = raw.get("ParentIndexNumber")
                    e = raw.get("IndexNumber")
                    ep = ""
                    if isinstance(s, int) and isinstance(e, int):
                        ep = f"S{s:02d}E{e:02d}"
                    out.append(WatchingItemVM(name=name, progress=pct, ep_label=ep))
                except Exception as e:
                    logger.detail("ignored exception in _label", exc_info=True)
                    continue
            return out
        except Exception:
            best_effort_log(logger, "获取 Emby 正在观看失败（已降级）", throttle_key="vm_watching")
            return []

    try:
        watching = await _load_emby_watching()
        if not watching:
            # Fallback: derive from recent items.
            for it in recent_items:
                title = (getattr(it, "display_title", None) or getattr(it, "text", None) or "").strip()
                if title:
                    watching.append(WatchingItemVM(name=title, progress=0, ep_label=""))
                if len(watching) >= 2:
                    break
        while len(watching) < 2:
            watching.append(WatchingItemVM(name="--", progress=0, ep_label=""))
        ctx.watching_items = watching[:2]
    except Exception:
        ctx.watching_items = [WatchingItemVM(name="--", progress=0, ep_label="") for _ in range(2)]

    # Upcoming + Featured pick: provider-pool (TMDB/Douban/IMDb/Bangumi) with fast timeout.
    tmdb = None
    http = None
    try:
        if app is not None:
            core_ctx = getattr(app.state, "ctx", None)
            tmdb = getattr(core_ctx, "tmdb_gateway", None) if core_ctx is not None else getattr(app.state, "tmdb_gateway", None)
            http = getattr(core_ctx, "http_client", None) if core_ctx is not None else getattr(app.state, "http_client", None)
    except Exception:
        tmdb = None
        http = None

    provider_data: Dict[str, Dict[str, Any]] = {}
    try:
        tasks: Dict[str, Any] = {}
        if tmdb is not None:
            tasks["tmdb_trending"] = _safe_await(
                tmdb.get_json("/trending/tv/day"),  # type: ignore[attr-defined]
                timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC,
                default={},
            )
            tasks["tmdb_airing_today"] = _safe_await(
                tmdb.get_json("/tv/airing_today"),  # type: ignore[attr-defined]
                timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC,
                default={},
            )
            tasks["tmdb_on_the_air"] = _safe_await(
                tmdb.get_json("/tv/on_the_air"),  # type: ignore[attr-defined]
                timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC,
                default={},
            )
        if http is not None:
            tasks["douban_trending"] = _safe_await(
                _fetch_douban_trending(http), timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC, default={}
            )
            tasks["imdb_trending"] = _safe_await(
                _fetch_imdb_trending(http), timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC, default={}
            )
            tasks["bangumi_calendar"] = _safe_await(
                _fetch_bangumi_calendar(http), timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC, default={}
            )
        if tasks:
            keys = list(tasks.keys())
            values = await asyncio.gather(*[tasks[k] for k in keys], return_exceptions=True)
            provider_data = {
                k: v if isinstance(v, dict) else {}
                for k, v in zip(keys, values)
            }
    except Exception:
        provider_data = {}

    def _pick_provider(*names: str) -> List[Dict[str, Any]]:
        for name in names:
            rows = (provider_data.get(name) or {}).get("results") or []
            if isinstance(rows, list) and rows:
                return [x for x in rows if isinstance(x, dict)]
        return []

    try:
        featured_name = ""
        featured_desc = ""
        results = _pick_provider("tmdb_trending", "douban_trending", "imdb_trending", "bangumi_calendar")
        if results:
            r0 = results[0] or {}
            featured_name = _normalize_title(r0)
            featured_desc = str(r0.get("overview") or "").strip()
        if not featured_name:
            for it in recent_items:
                featured_name = (getattr(it, "display_title", None) or getattr(it, "text", None) or "").strip()
                if featured_name:
                    break
        if not featured_desc:
            featured_desc = "根据你的入库与热榜动态，自动挑选当前最值得一看的内容。"
        ctx.featured_pick = FeaturedPickVM(name=featured_name or "--", desc=featured_desc)
    except Exception:
        ctx.featured_pick = FeaturedPickVM(name="--", desc="--")

    try:
        upcoming: List[UpcomingItemVM] = []
        # 1) airing_today as "今日"（TMDB）
        r1 = _pick_provider("tmdb_airing_today", "bangumi_calendar")
        for r in r1[:2]:
            name = _normalize_title(r)
            if name:
                upcoming.append(UpcomingItemVM(name=name, time_label="今日", is_today=True))

        # 2) on_the_air / other providers as "本周"
        r2 = _pick_provider("tmdb_on_the_air", "douban_trending", "imdb_trending", "bangumi_calendar")
        for r in r2:
            if len(upcoming) >= 3:
                break
            name = _normalize_title(r)
            if name and all(x.name != name for x in upcoming):
                upcoming.append(UpcomingItemVM(name=name, time_label="本周", is_today=False))

        if not upcoming:
            # Fallback: recent items as pseudo-upcoming
            for it in recent_items[:3]:
                title = (getattr(it, "display_title", None) or getattr(it, "text", None) or "").strip()
                if title:
                    upcoming.append(UpcomingItemVM(name=title, time_label="近期", is_today=False))

        while len(upcoming) < 3:
            upcoming.append(UpcomingItemVM(name="--", time_label="--", is_today=False))
        ctx.upcoming_items = upcoming[:3]
    except Exception:
        ctx.upcoming_items = [UpcomingItemVM(name="--", time_label="--", is_today=False) for _ in range(3)]

    # Cloud115 status (dashboard uses real healthcheck; stats keep a conservative summary)
    cloud115_cookie = ""
    try:
        cloud115_cookie = str(getattr(cur_settings, "CLOUD115_COOKIE", "") or "")
    except Exception:
        cloud115_cookie = ""

    if cloud115_cookie.strip():
        # Do NOT claim validity here; real connectivity comes from dashboard_health.
        ctx.stats.cloud_status = "已配置"
        ctx.stats.cloud_detail = "等待健康检查"

    # Hotlist stats
    try:
        from douban_hotlist.store import list_subscriptions

        subs = list_subscriptions() or []
        ctx.stats.hotlist_count = len(subs)
        keys = set()
        for s in subs:
            try:
                k = s.get("list_key") if isinstance(s, dict) else None
                if k:
                    keys.add(k)
            except Exception:
                logger.detail("ignored exception in _label", exc_info=True)
                continue
        ctx.stats.active_lists = len(keys)
    except Exception:
        # best-effort; never break rendering
        pass

    # Services status (prefer real connectivity from dashboard_health cache)
    # Telegram mode (still config-based)
    try:
        mode = str(getattr(cur_settings, "TG_BOT_MODE", "polling") or "polling").lower()
        ctx.services.telegram_mode = "Polling" if mode == "polling" else "Webhook"
    except Exception:
        ctx.services.telegram_mode = "Polling"

    # Configured flags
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

    # MediaHelp configured if base exists; token may still be missing
    try:
        mh_base = str(getattr(cur_settings, "MEDIAHELP_BASE", "") or getattr(cur_settings, "MEDIAHELP_BASE_URL", "") or "").strip()
    except Exception:
        mh_base = ""
    mh_cfg = bool(mh_base)

    # Read cached health results (if service is running)
    sv = None
    try:
        sv = (health or {}).get("services", None) if isinstance(health, dict) else None
    except Exception:
        sv = None

    def _get(name: str) -> dict:
        try:
            if isinstance(sv, dict):
                v = sv.get(name)
                if isinstance(v, dict):
                    return v
        except Exception:
            logger.detail("ignored exception in _get", exc_info=True)
            pass
        return {}

    emby_h = _get("emby")
    tg_h = _get("telegram")
    c115_h = _get("cloud115")
    mh_h = _get("mediahelp")

    # Final booleans (used by CSS)
    ctx.services.emby = bool(emby_h.get("ok")) if emby_h else bool(emby_cfg)
    ctx.services.telegram = bool(tg_h.get("ok")) if tg_h else bool(tg_cfg)
    ctx.services.cloud115 = bool(c115_h.get("ok")) if c115_h else bool(c115_cfg)
    ctx.services.mediahelp = bool(mh_h.get("ok")) if mh_h else bool((runtime_mediahelp or {}).get("have_token", False))

    # Labels/details (shown on dashboard)
    lab, det = _label(
        "emby",
        configured=emby_cfg,
        ok=bool(emby_h.get("ok")) if emby_h else ctx.services.emby,
        latency_ms=int(emby_h.get("latency_ms") or 0),
        err=str(emby_h.get("error") or ""),
    )
    ctx.services.emby_label, ctx.services.emby_detail = lab, det

    t_ok = bool(tg_h.get("ok")) if tg_h else ctx.services.telegram
    lab, det = _label(
        "telegram",
        configured=tg_cfg,
        ok=t_ok,
        latency_ms=int(tg_h.get("latency_ms") or 0),
        err=str(tg_h.get("error") or ""),
    )
    if tg_cfg and t_ok:
        ctx.services.telegram_label = ctx.services.telegram_mode
    elif tg_cfg and not t_ok:
        ctx.services.telegram_label = f"{ctx.services.telegram_mode} · {lab}"
    else:
        ctx.services.telegram_label = "未配置"
    ctx.services.telegram_detail = det

    lab, det = _label(
        "cloud115",
        configured=c115_cfg,
        ok=bool(c115_h.get("ok")) if c115_h else ctx.services.cloud115,
        latency_ms=int(c115_h.get("latency_ms") or 0),
        err=str(c115_h.get("error") or ""),
    )
    ctx.services.cloud115_label, ctx.services.cloud115_detail = lab, det

    mh_ok = bool(mh_h.get("ok")) if mh_h else ctx.services.mediahelp
    mh_err = str(mh_h.get("error") or "") if mh_h else ("token_missing" if mh_cfg and not ctx.services.mediahelp else "")
    lab, det = _label("mediahelp", configured=mh_cfg, ok=mh_ok, latency_ms=int(mh_h.get("latency_ms") or 0) if mh_h else 0, err=mh_err)
    if mh_cfg and not mh_ok and mh_err == "token_missing":
        ctx.services.mediahelp_label = "待刷新"
        ctx.services.mediahelp_detail = ""
    else:
        ctx.services.mediahelp_label, ctx.services.mediahelp_detail = lab, det

    # Weekly stats (last 7 days)
    # Prefer Emby (real added items). recent_store is capped (default 50) and will undercount.
    async def _load_emby_recent_added(days: int = 7) -> List[Dict[str, Any]]:
        try:
            base = str(getattr(cur_settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
            api_key = str(getattr(cur_settings, "EMBY_API_KEY", "") or "").strip()
            if not base or not api_key or app is None:
                return []

            http = None
            try:
                core_ctx = getattr(app.state, "ctx", None)
                http = getattr(core_ctx, "http_client", None) if core_ctx is not None else getattr(app.state, "http_client", None)
            except Exception:
                http = None
            if http is None:
                return []

            # first user
            uresp = await http.get(f"{base}/Users", params={"api_key": api_key}, timeout=6.0)
            if int(uresp.status_code) >= 400:
                return []
            users = uresp.json() or []
            if not users:
                return []
            uid = users[0].get("Id") or users[0].get("id")
            uid = str(uid or "").strip()
            if not uid:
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
            rresp = await http.get(f"{base}/Users/{uid}/Items", params=params, timeout=12.0)
            if int(rresp.status_code) >= 400:
                return []
            payload = rresp.json() or {}
            items = (payload.get("Items") or []) if isinstance(payload, dict) else []
            out: List[Dict[str, Any]] = []
            for it in items or []:
                if not isinstance(it, dict):
                    continue
                dc = it.get("DateCreated")
                if not dc:
                    continue
                try:
                    dt = parse_iso_datetime_utc(dc)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    else:
                        dt = dt.astimezone(timezone.utc)
                except Exception:
                    logger.detail("ignored exception in _get", exc_info=True)
                    continue
                if dt < cutoff:
                    break
                it["_dt"] = dt
                out.append(it)
            return out
        except Exception:
            best_effort_log(logger, "获取 Emby 最近添加失败（已降级）", throttle_key="vm_recent")
            return []

    try:
        emby_recent = await _load_emby_recent_added(7)
        if emby_recent:
            for it in emby_recent:
                t = str(it.get("Type") or "").lower()
                if t == "movie":
                    ctx.weekly.movie += 1
                elif t in ("episode", "series"):
                    ctx.weekly.series += 1
                else:
                    ctx.weekly.other += 1
                ctx.weekly.total += 1
        elif store is not None:
            # fallback: recent store timeline
            items = await store.snapshot()
            week_ago = datetime.now(timezone.utc) - timedelta(days=7)
            for item in items or []:
                try:
                    added_at = getattr(item, "added_at", None)
                    if not added_at:
                        continue
                    if isinstance(added_at, str):
                        added_at = parse_iso_datetime_utc(added_at)
                        if added_at.tzinfo is None:
                            added_at = added_at.replace(tzinfo=timezone.utc)
                        else:
                            added_at = added_at.astimezone(timezone.utc)
                    if added_at <= week_ago:
                        continue
                    media_type = (getattr(item, "media_type", "") or "").lower()
                    if media_type == "movie":
                        ctx.weekly.movie += 1
                    elif media_type in ("episode", "series"):
                        ctx.weekly.series += 1
                    else:
                        ctx.weekly.other += 1
                    ctx.weekly.total += 1
                except Exception:
                    logger.detail("ignored exception in _get", exc_info=True)
                    continue
    except Exception:
        # best-effort; never break rendering
        pass

    return ctx
