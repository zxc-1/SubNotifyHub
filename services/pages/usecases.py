from __future__ import annotations

import asyncio
from typing import Any, Dict, List

from core.admin_auth import load_admin_record
from core.logging import get_biz_logger_adapter, get_trace_id
from core.logging.best_effort import best_effort_log
from ports.settings_provider import get_settings
from services.pages.view_models import DashboardContext, build_dashboard_context

# Optional integrations
try:
    from integrations.emby.client import EmbyClient, EmbyConfig
except Exception:  # pragma: no cover
    EmbyClient = None  # type: ignore


ADMIN_PAGE_CONTEXT_TIMEOUT_SEC = 2.5
ADMIN_PAGE_RECENT_TIMEOUT_SEC = 1.5
ADMIN_PAGE_ADMIN_RECORD_TIMEOUT_SEC = 1.0


class PagesUsecase:
    """Usecases for rendering admin UI pages and lightweight UI APIs."""

    async def build_admin_page_context(self, *, request: Any) -> Dict[str, Any]:
        """Build template context for /admin page.

        Keeps route layer thin: route handles auth/redirect and TemplateResponse.
        """
        trace_id = getattr(getattr(request, "state", None), "trace_id", None) or get_trace_id()
        logger = get_biz_logger_adapter("ui.pages")
        logger = get_biz_logger_adapter("ui.pages")

        cur_settings = get_settings()
        ctx = getattr(request.app.state, "ctx", None)
        store = getattr(ctx, "recent_store", None) if ctx is not None else getattr(request.app.state, "recent_store", None)

        recent_entries: List[Any] = []
        recent_total = 0

        # display_max resolution (centralized state -> app.state -> store.cfg -> default)
        try:
            display_max = int(
                getattr(
                    ctx,
                    "recent_display_max",
                    getattr(
                        request.app.state,
                        "recent_display_max",
                        getattr(getattr(store, "cfg", None), "display_max", 12),
                    ),
                )
                or 12
            )
        except Exception:
            best_effort_log(logger, "ui.admin_page.display_max_parse_failed", extra={"trace_id": trace_id}, exc_info=True)
            display_max = 12

        if store is not None:
            try:
                recent_entries, recent_total = await asyncio.wait_for(
                    store.for_ui_render(display_max=display_max),
                    timeout=ADMIN_PAGE_RECENT_TIMEOUT_SEC,
                )
            except Exception:
                best_effort_log(
                    logger,
                    "ui.admin_page.recent_store_for_ui_render_failed",
                    extra={"trace_id": trace_id},
                    exc_info=True,
                )
                try:
                    recent_entries_all = await asyncio.wait_for(
                        store.snapshot(),
                        timeout=ADMIN_PAGE_RECENT_TIMEOUT_SEC,
                    )
                except Exception:
                    recent_entries_all = []
                recent_total = len(recent_entries_all)
                recent_entries = recent_entries_all[:display_max]

        # must_change_password authority: admin record; best-effort fall back to session
        must_change_password = bool(request.session.get("must_change_password", False))
        try:
            rec = (
                await asyncio.wait_for(
                    asyncio.to_thread(load_admin_record, settings=cur_settings),
                    timeout=ADMIN_PAGE_ADMIN_RECORD_TIMEOUT_SEC,
                )
                or {}
            )
            rec_flag = bool(rec.get("must_change_password", False))
            if rec_flag != bool(request.session.get("must_change_password", False)):
                request.session["must_change_password"] = rec_flag
            must_change_password = rec_flag
        except Exception:
            best_effort_log(logger, "ui.admin_page.load_admin_record_failed", extra={"trace_id": trace_id}, exc_info=True)

        # dashboard context (cards/stats/services/etc) is built elsewhere; keep best-effort
        try:
            dash_ctx = await asyncio.wait_for(
                build_dashboard_context(
                    is_authed=bool(getattr(request, "session", {}) and request.session.get("admin_logged_in")),
                    app=getattr(request, "app", None) or getattr(request, "scope", {}).get("app"),
                    cur_settings=cur_settings,
                    store=store,
                    runtime_mediahelp=getattr(getattr(request, "app", None), "state", None) and getattr(request.app.state, "runtime_mediahelp", None),
                    recent_total=recent_total,
                ),
                timeout=ADMIN_PAGE_CONTEXT_TIMEOUT_SEC,
            )
        except asyncio.TimeoutError:
            best_effort_log(
                logger,
                "ui.admin_page.build_dashboard_context_timeout",
                extra={"trace_id": trace_id, "timeout_sec": ADMIN_PAGE_CONTEXT_TIMEOUT_SEC},
            )
            dash_ctx = DashboardContext()
        except Exception:
            best_effort_log(logger, "ui.admin_page.build_dashboard_context_failed", extra={"trace_id": trace_id}, exc_info=True)
            dash_ctx = DashboardContext()

        # Normalize DashboardContext -> dict for template rendering
        try:
            if hasattr(dash_ctx, "to_dict"):
                dash_ctx = dash_ctx.to_dict()  # type: ignore[assignment]
        except Exception:
            dash_ctx = {}

        # recent_store UI list
        dash_ctx.update(
            {
                "recent_entries": recent_entries,
                "recent_total": recent_total,
                "must_change_password": must_change_password,
            }
        )
        return dash_ctx

    async def get_recent_json(self, *, request: Any, limit: int) -> Dict[str, Any]:  # noqa: C901  # modularity: ignore
        """Return recent items json for /admin/recent.json.

        Prefer Emby when configured, fallback to recent_store snapshot.
        """
        trace_id = getattr(getattr(request, "state", None), "trace_id", None) or get_trace_id()
        logger = get_biz_logger_adapter("ui.pages")

        # Prefer emby client if configured
        try:
            s = get_settings()
            base = str(getattr(s, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
            api_key = str(getattr(s, "EMBY_API_KEY", "") or "").strip()
            if base and api_key and EmbyClient is not None:
                lim = _recent_limit(limit)
                cfg = EmbyConfig(base_url=base, api_key=api_key)

                # NOTE: EmbyClient signature is EmbyClient(logger=...).
                # The previous code incorrectly used EmbyClient(base_url=..., api_key=...)
                # and called a non-existent get_recent_items(), causing an exception and
                # silently falling back to stale recent_store data.
                client = EmbyClient(logger=logger)

                raw_items = await client.recent_items(cfg, days=3650, limit=lim)

                def _primary_url(item: dict) -> str:
                    item_id = str(item.get("Id") or item.get("id") or "").strip()
                    if not item_id:
                        return ""

                    media_type = str(item.get("Type") or item.get("type") or "").strip().lower()
                    series_id = str(item.get("SeriesId") or item.get("seriesId") or "").strip()
                    series_tag = str(item.get("SeriesPrimaryImageTag") or "").strip()

                    image_tags = item.get("ImageTags") or {}
                    primary_tag = ""
                    if isinstance(image_tags, dict):
                        primary_tag = str(image_tags.get("Primary") or image_tags.get("primary") or "").strip()

                    target_id = series_id if (media_type in ("episode", "season", "series") and series_id) else item_id
                    tag = series_tag if (target_id == series_id and series_tag) else primary_tag

                    if tag:
                        return f"{cfg.base_url}/Items/{target_id}/Images/Primary?tag={tag}&api_key={cfg.api_key}"
                    return f"{cfg.base_url}/Items/{target_id}/Images/Primary?api_key={cfg.api_key}"

                async def _web_poster_url(raw_url: str) -> str:
                    if not raw_url:
                        return ""
                    try:
                        cache = getattr(getattr(request.app, "state", None), "poster_cache", None)
                        cache_remote_url = getattr(cache, "cache_remote_url", None)
                        if callable(cache_remote_url):
                            cached = await cache_remote_url(raw_url)
                            return str(cached or "").strip()
                    except (AttributeError, TypeError, ValueError, RuntimeError, OSError):
                        best_effort_log(logger, "ui.recent_json.emby_poster_cache_failed", extra={"trace_id": trace_id}, exc_info=True)
                    return ""

                def _detail_url(item: dict) -> str:
                    item_id = str(item.get("Id") or item.get("id") or "").strip()
                    if not item_id:
                        return ""
                    # Emby web UI item page (best-effort, works for most deployments)
                    return f"{cfg.base_url}/web/index.html#!/item?id={item_id}"

                items: list[dict] = []
                for it in (raw_items or [])[:lim]:
                    if not isinstance(it, dict):
                        continue
                    name = str(it.get("Name") or it.get("name") or "").strip()
                    media_type = str(it.get("Type") or it.get("type") or "").strip().lower()
                    series_name = str(it.get("SeriesName") or it.get("seriesName") or "").strip()
                    season_name = str(it.get("SeasonName") or it.get("seasonName") or "").strip()

                    display_title = name
                    if media_type == "episode" and series_name and name:
                        display_title = f"{series_name} · {name}"
                    elif series_name and not name:
                        display_title = series_name

                    meta_parts: list[str] = []
                    if media_type in ("episode", "season") and season_name:
                        meta_parts.append(season_name)
                    elif media_type == "series":
                        meta_parts.append("剧集")
                    elif media_type == "movie":
                        meta_parts.append("电影")

                    dc = str(it.get("DateCreated") or "").strip()
                    if dc:
                        meta_parts.append(dc.split("T", 1)[0])

                    raw_poster_url = _primary_url(it)
                    web_cover_url = await _web_poster_url(raw_poster_url)
                    poster_url = web_cover_url or "/static/img/poster_placeholder.svg"

                    items.append(
                        {
                            "media_type": media_type,
                            "display_title": display_title or "未知",
                            "display_meta_line": " · ".join([p for p in meta_parts if p]),
                            "poster_url": poster_url,
                            "web_cover_url": web_cover_url or poster_url,
                            "detail_url": _detail_url(it),
                            "added_at": dc,
                            "is_adult": False,
                        }
                    )

                return {"ok": True, "source": "emby", "items": items}
        except Exception:
            best_effort_log(logger, "ui.recent_json.emby_failed", extra={"trace_id": trace_id}, exc_info=True)

        # Fallback: recent_store
        ctx = getattr(request.app.state, "ctx", None)
        store = getattr(ctx, "recent_store", None) if ctx is not None else getattr(request.app.state, "recent_store", None)
        if store is None:
            return {"ok": True, "source": "none", "items": []}

        to_api_payload = getattr(store, "to_api_payload", None)
        if callable(to_api_payload):
            try:
                payload = await to_api_payload()
                if isinstance(payload, dict):
                    return _limit_recent_payload(payload, _recent_limit(limit))
            except Exception:
                best_effort_log(logger, "ui.recent_json.recent_store_api_payload_failed", extra={"trace_id": trace_id}, exc_info=True)

        try:
            entries = await store.snapshot()
        except Exception:
            best_effort_log(logger, "ui.recent_json.recent_store_snapshot_failed", extra={"trace_id": trace_id}, exc_info=True)
            entries = []

        # store entries may be dicts; keep front-end compatible
        lim = _recent_limit(limit)
        return {"ok": True, "source": "store", "items": entries[:lim]}


def _recent_limit(limit: int) -> int:
    try:
        return max(1, min(int(limit or 10), 50))
    except Exception:
        return 10


def _limit_recent_payload(payload: Dict[str, Any], limit: int) -> Dict[str, Any]:
    items = payload.get("items")
    if not isinstance(items, list):
        return payload
    limited = items[:limit]
    if len(limited) == len(items):
        return payload
    result = dict(payload)
    result["items"] = limited
    if "count" in result:
        result["count"] = len(limited)
    return result
