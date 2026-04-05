from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger
from core.metrics import metrics
from core.task_registry import create_task_logged
from settings.timeouts import TimeoutCategory, get_timeout
from settings.urls import get_tmdb_image_url

from .models import ForwardSubscribePayload
from .subscriptions_core import (
    _tmdb_title,
    _url_create_sub,
    fetch_tmdb_by_id,
    mh_execute_subscription,
    mh_get_defaults,
    mh_request_json,
    mh_search_media_by_name,
    mh_update_subscription_seasons,
    refresh_sub_cache,
)

biz = get_biz_logger(__name__)


class MediaHelpSubscriptionGateway:
    async def update_seasons(
        self,
        tmdb_id: int,
        seasons: list[int],
        *,
        ctx_notify: dict[str, Any],
    ) -> tuple[bool, str]:
        return await mh_update_subscription_seasons(tmdb_id, seasons, ctx_notify=ctx_notify)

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
        return await self._submit_create_request(body=body, title=title, selected_seasons=selected_seasons)

    async def execute_subscription(self, uuid: str) -> None:
        await mh_execute_subscription(uuid)

    def _extract_defaults(self, defaults: dict[str, Any]) -> tuple[str, str, str, str, str]:
        cloud_type = str((defaults or {}).get("cloud_type") or "")
        account_identifier = str((defaults or {}).get("account_identifier") or "")
        target_directory = str((defaults or {}).get("save_dir") or (defaults or {}).get("target_directory") or "")
        cron = str((defaults or {}).get("cron") or "0 */6 * * *")

        raw_quality = ""
        if isinstance(defaults, dict):
            raw_quality = str(defaults.get("quality") or defaults.get("quality_preference") or "").strip().lower()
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
            hit_id = meta.get("id") or meta.get("tmdb_id") or meta.get("tmdbid")
            try:
                hit_id_int = int(hit_id) if hit_id not in (None, "") else None
            except (ValueError, TypeError):
                hit_id_int = None
            if hit_id_int is not None and hit_id_int != tmdb_id:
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

        if meta is None or not _tmdb_title(meta):
            other_type = "movie" if media_type == "tv" else "tv"
            meta_other = await fetch_tmdb_by_id(tmdb_id, other_type)
            if meta_other is not None and _tmdb_title(meta_other):
                return meta_other, other_type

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
            poster_path = meta.get("poster_path") or "" if isinstance(meta, dict) else ""
            if poster_path and not poster_path.startswith("http"):
                poster_path = get_tmdb_image_url(poster_path)
            if tmdb_id and not poster_path:
                meta_poster = await fetch_tmdb_by_id(tmdb_id, media_type)
                if isinstance(meta_poster, dict):
                    poster_path = meta_poster.get("poster_path") or ""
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

        if status_code == 400 and isinstance(data, dict):
            message = str(data.get("message") or "").strip()
            if "已存在相同配置" in message or ("已存在" in message and "订阅" in message):
                return "exists", resp_text, {"title": title, "selected_seasons": list(selected_seasons), "detail": short_detail}

        if status_code != 200:
            return "failed", resp_text or short_detail, {"title": title, "selected_seasons": list(selected_seasons), "detail": short_detail}

        if err:
            detail = f"MediaHelp 创建返回非 JSON: {err}"
            return "failed", resp_text or detail, {"title": title, "selected_seasons": list(selected_seasons), "detail": detail}

        if not isinstance(data, dict):
            data = {}

        code = data.get("code")
        message = str(data.get("message") or "").strip()
        if code not in (None, 0, 200):
            detail = f"MediaHelp 创建订阅失败: code={code}, message={message}"
            return "failed", resp_text or detail, {"title": title, "selected_seasons": list(selected_seasons), "detail": detail}

        create_task_logged(refresh_sub_cache(force=True), name="refresh_sub_cache", log=biz)
        metrics.inc("forwardbridge_sub_create")
        return "created", resp_text or message or "created", {"title": title, "selected_seasons": list(selected_seasons)}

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
