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


def _recent_limit(limit: int) -> int:
    return int(max(1, min(int(limit or 10), 50)))


def _emby_recent_settings() -> tuple[str, str]:
    settings = get_settings()
    base = str(getattr(settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
    api_key = str(getattr(settings, "EMBY_API_KEY", "") or "").strip()
    return base, api_key


def _emby_primary_url(item: dict, cfg: Any) -> str:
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


def _emby_detail_url(item: dict, cfg: Any) -> str:
    item_id = str(item.get("Id") or item.get("id") or "").strip()
    if not item_id:
        return ""
    return f"{cfg.base_url}/web/index.html#!/item?id={item_id}"


def _emby_display_title(item: dict, *, media_type: str) -> str:
    name = str(item.get("Name") or item.get("name") or "").strip()
    series_name = str(item.get("SeriesName") or item.get("seriesName") or "").strip()
    if media_type == "episode" and series_name and name:
        return f"{series_name} · {name}"
    if series_name and not name:
        return series_name
    return name


def _emby_meta_line(item: dict, *, media_type: str, date_created: str) -> str:
    season_name = str(item.get("SeasonName") or item.get("seasonName") or "").strip()
    meta_parts: list[str] = []
    if media_type in ("episode", "season") and season_name:
        meta_parts.append(season_name)
    elif media_type == "series":
        meta_parts.append("剧集")
    elif media_type == "movie":
        meta_parts.append("电影")
    if date_created:
        meta_parts.append(date_created.split("T", 1)[0])
    return " · ".join([p for p in meta_parts if p])


def _emby_recent_json_item(item: dict, cfg: Any) -> dict[str, Any]:
    media_type = str(item.get("Type") or item.get("type") or "").strip().lower()
    date_created = str(item.get("DateCreated") or "").strip()
    return {
        "media_type": media_type,
        "display_title": _emby_display_title(item, media_type=media_type) or "未知",
        "display_meta_line": _emby_meta_line(item, media_type=media_type, date_created=date_created),
        "poster_url": _emby_primary_url(item, cfg),
        "detail_url": _emby_detail_url(item, cfg),
        "added_at": date_created,
        "is_adult": False,
    }


async def _recent_json_from_emby(*, limit: int, logger: Any) -> Dict[str, Any] | None:
    base, api_key = _emby_recent_settings()
    if not base or not api_key or EmbyClient is None:
        return None
    lim = _recent_limit(limit)
    cfg = EmbyConfig(base_url=base, api_key=api_key)
    client = EmbyClient(logger=logger)
    raw_items = await client.recent_items(cfg, days=3650, limit=lim)
    items = [_emby_recent_json_item(item, cfg) for item in (raw_items or [])[:lim] if isinstance(item, dict)]
    return {"ok": True, "source": "emby", "items": items}


def _recent_store_from_request(request: Any) -> Any:
    ctx = getattr(request.app.state, "ctx", None)
    return getattr(ctx, "recent_store", None) if ctx is not None else getattr(request.app.state, "recent_store", None)


async def _recent_json_from_store(
    *,
    request: Any,
    limit: int,
    logger: Any,
    trace_id: str,
) -> Dict[str, Any]:
    store = _recent_store_from_request(request)
    if store is None:
        return {"ok": True, "source": "none", "items": []}
    try:
        entries = await store.snapshot()
    except Exception:
        best_effort_log(logger, "ui.recent_json.recent_store_snapshot_failed", extra={"trace_id": trace_id}, exc_info=True)
        entries = []
    return {"ok": True, "source": "store", "items": entries[: _recent_limit(limit)]}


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

    async def get_recent_json(self, *, request: Any, limit: int) -> Dict[str, Any]:
        """Return recent items json for /admin/recent.json.

        Prefer Emby when configured, fallback to recent_store snapshot.
        """
        trace_id = getattr(getattr(request, "state", None), "trace_id", None) or get_trace_id()
        logger = get_biz_logger_adapter("ui.pages")

        try:
            emby_result = await _recent_json_from_emby(limit=limit, logger=logger)
            if emby_result is not None:
                return emby_result
        except Exception:
            best_effort_log(logger, "ui.recent_json.emby_failed", extra={"trace_id": trace_id}, exc_info=True)

        return await _recent_json_from_store(request=request, limit=limit, logger=logger, trace_id=trace_id)
