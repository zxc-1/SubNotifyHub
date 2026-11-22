from __future__ import annotations

import asyncio
from typing import Any

import httpx

from core.logging import get_biz_logger
from core.metrics import metrics
from core.task_registry import create_task_logged
from settings.timeouts import TimeoutCategory, get_timeout
from settings.urls import get_tmdb_image_url

from .models import ForwardSubscribePayload
from .subscription_mutation import before_subscription_mutation
from .subscription_receipts import begin_create, clear_state
from .subscriptions_core import (
    _tmdb_title,
    _url_create_sub,
    fetch_tmdb_by_id,
    mh_execute_subscription,
    mh_get_defaults,
    mh_request_json,
    mh_search_media_by_name,
    refresh_sub_cache,
)
from .subscriptions_core import (
    mh_update_subscription_seasons as mh_update_subscription_seasons,
)

biz = get_biz_logger(__name__)


def _str_default(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return default
    return default


def _schedule_refresh_sub_cache_best_effort() -> None:
    coro = refresh_sub_cache(force=True)
    try:
        create_task_logged(coro, name="refresh_sub_cache", log=biz)
    except (RuntimeError, ValueError) as e:
        try:
            coro.close()
        except RuntimeError:
            pass
        biz.warn_once(
            "⚠️ 非关键异常已忽略：创建订阅后调度刷新订阅缓存失败（已忽略）。建议：稍后手动刷新或等待下一轮同步。",
            原因=type(e).__name__,
        )


class MediaHelpSubscriptionGateway:
    async def update_seasons(
        self,
        tmdb_id: int,
        seasons: list[int],
        *,
        ctx_notify: dict[str, Any],
        media_type: str = "",
        entry: dict[str, Any] | None = None,
        execute_pending: bool = False,
    ) -> tuple[bool, str]:
        from .sub_ops import update_seasons_locked

        if entry is None:
            return await mh_update_subscription_seasons(tmdb_id, seasons, ctx_notify=ctx_notify, media_type=media_type)
        return await update_seasons_locked(tmdb_id, seasons, media_type=media_type, entry=entry, ctx_notify=ctx_notify, execute_pending=execute_pending)

    async def create_subscription(
        self,
        payload: ForwardSubscribePayload,
        *,
        tmdb_id: int,
        media_type: str,
        selected_seasons: list[int],
        ctx_notify: dict[str, Any],
    ) -> tuple[str, str, dict[str, Any]]:
        cloud_type, account_identifier, target_directory, cron, quality_pref = self._extract_defaults(await mh_get_defaults())
        meta, media_type = await self._resolve_meta(payload, tmdb_id=tmdb_id, media_type=media_type)
        body, title = await self._build_create_body(
            payload,
            tmdb_id=tmdb_id,
            media_type=media_type,
            meta=meta,
            cloud_type=cloud_type,
            account_identifier=account_identifier,
            target_directory=target_directory,
            cron=cron,
            quality_pref=quality_pref,
            selected_seasons=selected_seasons,
        )
        begin_create(media_type, tmdb_id)
        try:
            before_subscription_mutation("create", media_type, tmdb_id)
        except Exception:
            # No request has been sent while checking the caller's current rules.
            clear_state(media_type, tmdb_id)
            raise
        return await self._submit_create_request(body=body, title=title, selected_seasons=selected_seasons)

    async def execute_subscription(self, uuid: str) -> tuple[bool, str]:
        return await mh_execute_subscription(uuid)

    def _extract_defaults(self, defaults: dict[str, Any]) -> tuple[str, str, str, str, str]:
        defaults = defaults if isinstance(defaults, dict) else {}
        cloud_type = _str_default(defaults.get("cloud_type"))
        account_identifier = _str_default(defaults.get("account_identifier"))
        target_directory = _str_default(defaults.get("save_dir") or defaults.get("target_directory"))
        cron = _str_default(defaults.get("cron"), "0 */6 * * *") or "0 */6 * * *"

        raw_quality = _str_default(defaults.get("quality") or defaults.get("quality_preference")).strip().lower()
        quality_pref = "auto" if not raw_quality or raw_quality == "1080p" else raw_quality
        return cloud_type, account_identifier, target_directory, cron, quality_pref

    async def _resolve_meta(
        self,
        payload: ForwardSubscribePayload,
        *,
        tmdb_id: int,
        media_type: str,
    ) -> tuple[dict[str, Any] | None, str]:
        name = (payload.name or "").strip()
        meta: dict[str, Any] | None
        if name:
            meta = await mh_search_media_by_name(name, media_type, prefer_tmdb_id=tmdb_id, prefer_year=payload.year)
        else:
            meta = await mh_search_media_by_name(str(tmdb_id), media_type, prefer_tmdb_id=tmdb_id, prefer_year=payload.year)

        if tmdb_id and isinstance(meta, dict):
            hit_ids: list[int] = []
            for key in ("id", "tmdb_id", "tmdbid"):
                raw_hit_id = meta.get(key)
                if raw_hit_id in (None, "") or isinstance(raw_hit_id, bool):
                    continue
                try:
                    hit_ids.append(int(raw_hit_id))
                except (ValueError, TypeError):
                    continue
            if hit_ids and tmdb_id not in hit_ids:
                meta = None

        if not tmdb_id:
            return meta, media_type

        need_enrich = meta is None or not _tmdb_title(meta) or not (meta or {}).get("poster_path")
        if need_enrich:
            meta_same = await fetch_tmdb_by_id(tmdb_id, media_type)
            if meta_same is not None and _tmdb_title(meta_same):
                meta = meta_same
            elif meta is None:
                meta = meta_same

        return meta, media_type

    async def _build_create_body(
        self,
        payload: ForwardSubscribePayload,
        *,
        tmdb_id: int,
        media_type: str,
        meta: dict[str, Any] | None,
        cloud_type: str,
        account_identifier: str,
        target_directory: str,
        cron: str,
        quality_pref: str,
        selected_seasons: list[int],
    ) -> tuple[dict[str, Any], str]:
        title, original_title, release_date, overview, poster_path, vote_average, search_keywords = await self._build_meta_fields(
            payload,
            tmdb_id=tmdb_id,
            media_type=media_type,
            meta=meta,
        )
        name = (payload.name or "").strip()
        body = {
            "tmdb_id": tmdb_id,
            "title": title,
            "original_title": original_title,
            "media_type": media_type,
            "release_date": release_date,
            "overview": overview,
            "poster_path": poster_path,
            "vote_average": vote_average,
            "search_keywords": search_keywords,
            "quality_preference": quality_pref,
            "target_directory": target_directory,
            "target_dir_id": "",
            "target_path": "",
            "cron": cron,
            "cloud_type": cloud_type,
            "account_identifier": account_identifier,
            "custom_name": name or title,
            "selected_seasons": list(selected_seasons),
            "user_custom_links": [],
        }
        return body, title

    async def _build_meta_fields(
        self,
        payload: ForwardSubscribePayload,
        *,
        tmdb_id: int,
        media_type: str,
        meta: dict[str, Any] | None,
    ) -> tuple[str, str, str, str, str, int | float, str]:
        name = (payload.name or "").strip()
        if meta:
            title = _tmdb_title(meta) or (name or "未知标题")
            original_title = (meta.get("original_title") or meta.get("original_name") or title) if isinstance(meta, dict) else title
            release_date = (meta.get("release_date") or meta.get("first_air_date") or "") if isinstance(meta, dict) else ""
            overview = meta.get("overview") or "" if isinstance(meta, dict) else ""
            poster_value = meta.get("poster_path") if isinstance(meta, dict) else ""
            poster_path = poster_value if isinstance(poster_value, str) else ""
            if poster_path and not poster_path.startswith("http"):
                poster_path = get_tmdb_image_url(poster_path)
            if tmdb_id and not poster_path:
                try:
                    meta_poster = await fetch_tmdb_by_id(tmdb_id, media_type)
                except (httpx.HTTPError, OSError, asyncio.TimeoutError, RuntimeError, ValueError, TypeError) as e:
                    biz.warn_once(
                        "⚠️ 非关键异常已忽略：TMDB 海报补拉失败（已忽略），将继续创建订阅。建议稍后检查 TMDB 连通性或手动刷新海报。",
                        tmdb_id=tmdb_id,
                        media_type=media_type,
                        原因=type(e).__name__,
                    )
                    meta_poster = None
                if isinstance(meta_poster, dict):
                    poster_value = meta_poster.get("poster_path") or ""
                    poster_path = poster_value if isinstance(poster_value, str) else ""
                    if poster_path and not poster_path.startswith("http"):
                        poster_path = get_tmdb_image_url(poster_path)
            vote_average = meta.get("vote_average") or 0 if isinstance(meta, dict) else 0
            search_keywords = name or title
            return title, original_title, release_date, overview, poster_path, vote_average, search_keywords

        title = name or f"TMDB:{tmdb_id}"
        return title, title, "", "", "", 0, title

    async def _submit_create_request(
        self,
        *,
        body: dict[str, Any],
        title: str,
        selected_seasons: list[int],
    ) -> tuple[str, str, dict[str, Any]]:
        status_code, data, err, text_snip = await mh_request_json(
            "POST",
            _url_create_sub(),
            ctx="subscription/create",
            default={},
            json=body,
            timeout=int(get_timeout(TimeoutCategory.HTTP_LONG)),
        )
        resp_text = text_snip or ""
        short_detail = self._build_short_detail(status_code, data, resp_text)

        if isinstance(data, dict) and (status_code == 400 or (status_code == 200 and data.get("code") == 400)):
            message = str(data.get("message") or "").strip()
            if "已存在相同配置" in message or ("已存在" in message and "订阅" in message):
                return "exists", resp_text, {"title": title, "selected_seasons": list(selected_seasons), "detail": short_detail}

        if status_code != 200:
            return (
                "failed",
                resp_text or short_detail,
                {
                    "title": title,
                    "selected_seasons": list(selected_seasons),
                    "detail": short_detail,
                    "definitely_rejected": status_code in (400, 401, 403, 404, 405, 422),
                },
            )

        if err:
            detail = f"MediaHelp 创建返回非 JSON: {err}"
            return "failed", resp_text or detail, {"title": title, "selected_seasons": list(selected_seasons), "detail": detail}

        if not isinstance(data, dict):
            detail = "MediaHelp 创建返回非对象 JSON"
            return "failed", resp_text or detail, {"title": title, "selected_seasons": list(selected_seasons), "detail": detail}

        if not data:
            detail = "MediaHelp 创建返回非 JSON" if resp_text else "MediaHelp 创建返回空 JSON"
            return "failed", resp_text or detail, {"title": title, "selected_seasons": list(selected_seasons), "detail": detail}

        code = data.get("code")
        message = str(data.get("message") or "").strip()
        if code not in (None, 0, 200):
            detail = f"MediaHelp 创建订阅失败: code={code}, message={message}"
            return (
                "failed",
                resp_text or detail,
                {
                    "title": title,
                    "selected_seasons": list(selected_seasons),
                    "detail": detail,
                    "definitely_rejected": code in (400, 401, 403, 404, 405, 410, 422),
                },
            )

        metrics.inc("forwardbridge_sub_create")
        return (
            "created",
            resp_text or message or "created",
            {
                "title": title,
                "selected_seasons": list(selected_seasons),
                "uuid": _response_uuid(data),
            },
        )

    def _build_short_detail(self, status_code: int, data: Any, resp_text: str) -> str:
        short_detail = resp_text or f"HTTP {status_code}"
        if not isinstance(data, dict):
            return short_detail

        err_code = data.get("code")
        err_msg = str(data.get("message") or "").strip()
        if err_msg and err_code is not None:
            return f"HTTP {status_code} / code={err_code}: {err_msg}"
        if err_msg:
            return f"HTTP {status_code}: {err_msg}"
        return short_detail


def _response_uuid(data: dict[str, Any]) -> str | None:
    """Accept explicit UUID fields only; numeric IDs are not UUID evidence."""
    for source in (data, data.get("data"), data.get("subscription"), data.get("subscription_info")):
        if isinstance(source, dict) and isinstance(source.get("uuid"), str) and source["uuid"].strip():
            return source["uuid"].strip()
    return None
