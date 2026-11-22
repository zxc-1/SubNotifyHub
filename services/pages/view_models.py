"""Admin UI view-models and dashboard context builder.

Dashboard home API and historical admin templates expect several objects to always exist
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
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.logging import best_effort_log, get_biz_logger_adapter
from core.secret_mask import redact_secrets_in_text

logger = get_biz_logger_adapter("emby_notifier.admin")

# ---------- Home dashboard (Overview) view-models ----------


@dataclass
class FeaturedPickVM:
    """ "今日精选"（首页右侧）"""

    name: str = ""
    desc: str = ""
    poster: str = ""  # 竖版海报 URL（TMDB w500 拼接）；无则前端降级为纯文字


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
    # TMDB w1280 横版 backdrop，高分电影，全部验证可访问（2026-06）
    "https://image.tmdb.org/t/p/w1280/rSPw7tgCH9c6NqICZef4kZjFOQ5.jpg",
    "https://image.tmdb.org/t/p/w1280/qdIMHd4sEfJSckfVJfKQvisL02a.jpg",
    "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg",
    "https://image.tmdb.org/t/p/w1280/hZkgoQYus5vegHoetLkCJzb17zJ.jpg",
    "https://image.tmdb.org/t/p/w1280/suaEOtk1N1sgg2MTM7oZd2cfVp3.jpg",
    "https://image.tmdb.org/t/p/w1280/9BBTo63ANSmhC4e6r62OJFuK2GL.jpg",
    "https://image.tmdb.org/t/p/w1280/oU7Oq2kFAAlGqbU4VoAE36g4hoI.jpg",
    "https://image.tmdb.org/t/p/w1280/pIkRyD18kl4FhoCNQuWxWu5cBLM.jpg",
    "https://image.tmdb.org/t/p/w1280/1E5baAaEse26fej7uHcjOgEE2t2.jpg",
    "https://image.tmdb.org/t/p/w1280/mMtUybQ6hL24FXo0F3Z4j2KG7kZ.jpg",
    "https://image.tmdb.org/t/p/w1280/kXfqcdQKsToO0OUXHcrrNCHDBzO.jpg",
    "https://image.tmdb.org/t/p/w1280/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg",
    "https://image.tmdb.org/t/p/w1280/qJ2tW6WMUDux911r6m7haRef0WH.jpg",
    "https://image.tmdb.org/t/p/w1280/8ZTVqvKDQ8emSGUEMjsS4yHAwrp.jpg",
    "https://image.tmdb.org/t/p/w1280/7RyHsO4yDXtBv1zUU3mTpHeQ0d5.jpg",
    "https://image.tmdb.org/t/p/w1280/AiAm0EtDvyGqNpVoieRw4u65vD1.jpg",
    "https://image.tmdb.org/t/p/w1280/ow3wq89wM8qd5X7hWKxiRfsFf9C.jpg",
    "https://image.tmdb.org/t/p/w1280/zb6fM1CX41D9rF9hdgclu0peUmy.jpg",
    "https://image.tmdb.org/t/p/w1280/9n2tJBplPbgR2ca05hS5CKXwP2c.jpg",
    "https://image.tmdb.org/t/p/w1280/dqK9Hag1054tghRQSqLSfrkvQnA.jpg",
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
    try:
        target_n = int(target)
    except Exception:
        target_n = 24
    if target_n <= 0:
        return []

    out: List[str] = []
    seen: set[str] = set()
    for raw in urls or []:
        u = str(raw or "").strip()
        # 带 Emby api_key 这类密钥的地址不发给浏览器（Emby 最近入库查不了时会退回推送记录里的原始海报地址）
        if not u or u in seen or redact_secrets_in_text(u) != u:
            continue
        seen.add(u)
        out.append(u)
        if len(out) >= target_n:
            return out[:target_n]

    # Fill with unique defaults first (bounded, no unbounded loops).
    for poster in DEFAULT_POSTERS:
        if poster in seen:
            continue
        seen.add(poster)
        out.append(poster)
        if len(out) >= target_n:
            return out[:target_n]

    # If still not enough, repeat from the existing pool to reach target.
    pool = list(out) if out else list(DEFAULT_POSTERS)
    if not pool:
        return []
    need = target_n - len(out)
    for i in range(need):
        out.append(pool[i % len(pool)])

    return out[:target_n]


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
    # Backward-compatible booleans used by dashboard home payload/UI classes.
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
    media_total: int = 0
    recent_count: int = 0
    weekly_additions: int = 0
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


async def _load_dashboard_stats_context(*, app: Optional[Any]) -> Dict[str, Any]:
    if app is None:
        return {}

    from services.dashboard.usecases import DashboardUsecase

    result = await DashboardUsecase(logger=logger).get_stats(app=app)
    payload = result.get("payload") if isinstance(result, dict) else {}
    if not isinstance(payload, dict):
        return {}

    return {
        "stats": {
            "media_total": _safe_int(payload.get("media_total")),
            "weekly_additions": _safe_int(payload.get("weekly_additions")),
            "hotlist_count": _safe_int(payload.get("hotlist_count")),
            "active_lists": _safe_int(payload.get("active_lists")),
            "pending_count": _safe_int(payload.get("pending_count")),
        }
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

    from services.pages.dashboard_discovery_loader import load_dashboard_discovery_context
    from services.pages.dashboard_recent_loader import load_dashboard_recent_context
    from services.pages.dashboard_service_loader import load_dashboard_service_context
    from services.pages.dashboard_watch_loader import load_dashboard_watch_context

    ctx = DashboardContext()
    try:
        ctx.stats.recent_count = int(recent_total or 0)
    except Exception:
        ctx.stats.recent_count = 0

    if not is_authed:
        return ctx

    try:
        health = getattr(app.state, "dashboard_health", None) if app is not None else None
    except Exception:
        health = None

    recent_task = asyncio.create_task(
        load_dashboard_recent_context(
            app=app,
            cur_settings=cur_settings,
            store=store,
            recent_total=recent_total,
            limit=12,
        )
    )
    patches = await asyncio.gather(
        recent_task,
        load_dashboard_watch_context(app=app, cur_settings=cur_settings, recent_context_task=recent_task),
        load_dashboard_discovery_context(app=app, recent_context_task=recent_task),
        load_dashboard_service_context(
            app=app,
            cur_settings=cur_settings,
            runtime_mediahelp=runtime_mediahelp,
            health=health,
            recent_context_task=recent_task,
            recent_total=recent_total,
        ),
        _load_dashboard_stats_context(app=app),
        return_exceptions=True,
    )

    for patch in patches:
        if isinstance(patch, Exception) or not isinstance(patch, dict):
            continue
        _merge_dashboard_patch(ctx, patch)
    return ctx


async def build_dashboard_home_context(
    *,
    is_authed: bool,
    app: Optional[Any] = None,
    cur_settings: Optional[Any] = None,
    store: Optional[Any] = None,
    recent_total: int = 0,
) -> DashboardContext:
    """Build only dashboard home panels.

    The SPA calls /admin/api/dashboard/stats, /services, /chart and /recent
    separately.  The home endpoint must therefore avoid running those heavier
    loaders again, otherwise a browser refresh fans out duplicate Emby/health
    requests and can briefly render an empty dashboard while slow calls finish.
    """

    from services.pages.dashboard_discovery_loader import load_dashboard_discovery_context
    from services.pages.dashboard_recent_loader import load_dashboard_recent_context
    from services.pages.dashboard_watch_loader import load_dashboard_watch_context

    ctx = DashboardContext()
    if not is_authed:
        return ctx

    recent_task = asyncio.create_task(
        load_dashboard_recent_context(
            app=app,
            cur_settings=cur_settings,
            store=store,
            recent_total=recent_total,
            limit=12,
            prefer_emby=False,
        )
    )

    patches = await asyncio.gather(
        recent_task,
        load_dashboard_watch_context(app=app, cur_settings=cur_settings, recent_context_task=recent_task),
        load_dashboard_discovery_context(app=app, recent_context_task=recent_task),
        return_exceptions=True,
    )

    for patch in patches:
        if isinstance(patch, Exception) or not isinstance(patch, dict):
            continue
        _merge_dashboard_patch(ctx, patch)
    return ctx


def _merge_dashboard_patch(ctx: DashboardContext, patch: Dict[str, Any]) -> None:
    for key, value in (patch or {}).items():
        if key == "recent_items":
            continue
        if key in {"services", "stats", "weekly"} and isinstance(value, dict):
            target = getattr(ctx, key)
            for field_name, field_value in value.items():
                setattr(target, field_name, field_value)
            continue
        if value is not None:
            setattr(ctx, key, value)


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value or default)
    except Exception:
        return default
