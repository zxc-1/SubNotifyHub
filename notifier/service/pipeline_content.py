from __future__ import annotations

import re
from typing import Any, Dict, List

from core.logging import get_biz_logger
from core.media_identity import build_media_sig
from domain.events import CoversResolvedContext, NotificationJob
from domain.models import EmbyItem, NotificationContent
from notifier.service.process_utils import _guess_resolution_from_item_raw, _guess_resolution_from_path
from settings.runtime import get_settings
from settings.urls import get_tmdb_detail_url

biz = get_biz_logger(__name__)


def _strip_duplicate_code_prefix(title: str, code: str) -> str:
    """If `title` already starts with the same AV code, strip the duplicated prefix.

    This avoids UI titles like: "MIDV-999 MIDV-999 xxx".

    Matching is tolerant to separators:
      - MIDV-999 / MIDV_999 / MIDV 999 / MIDV999
    """

    if not title or not code:
        return title

    t = str(title).strip()
    c = str(code).strip()
    if not t or not c:
        return title

    def _norm(s: str) -> str:
        return re.sub(r"[^A-Za-z0-9]", "", s).upper()

    nc = _norm(c)

    # Prefer structured match: PREFIX + DIGITS at the beginning.
    m = re.match(r"^\s*([A-Za-z]{2,8})\s*[-_\s]?\s*(\d{2,7})\b", t)
    if m:
        nt = _norm(m.group(1) + m.group(2))
        if nt == nc:
            # remove matched prefix and following punctuation/spaces
            prefix = m.group(0)
            t2 = re.sub(r"^\s*" + re.escape(prefix) + r"\s*[:：\-_=\s]*", "", t).strip()
            return t2 or t

    # Fallback: exact string prefix (case-insensitive)
    if t.upper().startswith(c.upper()):
        t2 = t[len(c) :].lstrip(" \t:：-_—=")
        return t2 or t

    return title


def _build_media_key(*, payload: Dict[str, Any], item: EmbyItem, path: str, is_adult: bool) -> str:
    """Build a stable identity for the same media entry (single source of truth).

    This is a thin wrapper around core.media_identity.build_media_sig so the
    pipeline/webhook/worker share identical semantics.
    """
    try:
        lib_id = str(payload.get("LibraryId") or payload.get("libraryId") or "").strip()
    except (AttributeError, TypeError, KeyError):
        lib_id = ""

    return build_media_sig(
        item_id=getattr(item, "Id", "") or "",
        item_path=path or "",
        item_name=getattr(item, "Name", "") or "",
        library_id=lib_id,
        is_adult_hint=bool(is_adult),
        item_type=getattr(item, "Type", "") or "",
        series_id=getattr(item, "SeriesId", "") or "",
        series_name=getattr(item, "SeriesName", "") or "",
        season_number=getattr(item, "ParentIndexNumber", None),
        episode_number=getattr(item, "IndexNumber", None),
        episode_strategy=get_settings().EPISODE_DEDUP_STRATEGY,
    )


def _build_display_title(*, local_meta_final, item: EmbyItem, is_adult: bool, nfo_meta) -> str:  # type: ignore[no-untyped-def]
    if is_adult:
        code = getattr(local_meta_final, "code", None) or (getattr(nfo_meta, "code", None) if nfo_meta is not None else None)
        title_for_display = getattr(local_meta_final, "title", None) or item.Name
        if code:
            title_for_display = _strip_duplicate_code_prefix(str(title_for_display), str(code))
        return f"🔞 {code} {title_for_display}" if code else f"🔞 {title_for_display}"

    title_for_display = getattr(local_meta_final, "title", None) or item.Name
    media_type = getattr(local_meta_final, "media_type", None) or item.Type
    series_name = getattr(local_meta_final, "series_name", None)
    if media_type in ("Episode", "Season") and series_name:
        season_number = local_meta_final.season_number or 0
        episode_number = local_meta_final.episode_number or 0
        if season_number and episode_number:
            return f"{series_name} S{season_number:02d}E{episode_number:02d}"
        return series_name
    return title_for_display


def _resolve_resolution(local_meta_final, mediainfo, item_raw: Dict[str, Any]) -> str | None:  # type: ignore[no-untyped-def]
    resolution = getattr(local_meta_final, "resolution", None)
    if resolution:
        return resolution

    height = None
    if mediainfo is not None and getattr(mediainfo, "video", None) is not None:
        try:
            height = mediainfo.video.height
        except (AttributeError, TypeError):
            height = None
    if height is None:
        height = _guess_resolution_from_item_raw(item_raw)
    if height is None:
        try:
            if getattr(local_meta_final, "path", None):
                height = _guess_resolution_from_path(str(local_meta_final.path))
        except (ValueError, TypeError, OSError):
            height = None
    if height is None:
        return None
    try:
        if height >= 2000:
            return "4K"
        if height >= 1000:
            return "1080p"
        return f"{height}p"
    except (ValueError, TypeError):
        return None


def _build_adult_meta_line(year_str: str, region_bucket_ui: str, resolution: str | None, nfo_meta) -> str:  # type: ignore[no-untyped-def]
    score_local = None
    score_critic = None
    score_jav = None
    if nfo_meta is not None and getattr(nfo_meta, "ratings", None):
        try:
            for rating in nfo_meta.ratings:
                source = (rating.source or "").lower()
                if source in ("local",) and score_local is None:
                    score_local = (rating.value, rating.max_value or 10.0)
                elif source in ("critic",) and score_critic is None:
                    score_critic = (rating.value, rating.max_value or 100.0)
                elif "jav" in source and score_jav is None:
                    score_jav = (rating.value, rating.max_value or 5.0)
        except (AttributeError, TypeError, ValueError) as exc:
            biz.detail(f"解析 NFO ratings 失败 - 原因={type(exc).__name__}")

    def _fmt_rating(prefix: str, rating_tuple):
        if not rating_tuple:
            return None
        value, max_value = rating_tuple
        max_value = max_value or 10.0
        max_str = str(int(max_value)) if float(max_value).is_integer() else f"{max_value:g}"
        return f"{prefix} {value:.1f}/{max_str}"

    meta_parts: List[str] = [year_str, region_bucket_ui]
    if resolution:
        meta_parts.append(resolution)

    rating_parts = [part for part in (_fmt_rating("Ⓛ", score_local), _fmt_rating("Ⓒ", score_critic), _fmt_rating("Ⓙ", score_jav)) if part]
    if rating_parts:
        meta_parts.append("📊 " + " · ".join(rating_parts))
    return " · ".join([part for part in meta_parts if part])


def _build_non_adult_meta_line(
    *,
    year_str: str,
    region_bucket_ui: str,
    resolution: str | None,
    tmdb_meta,
    local_meta_final,
) -> str:  # type: ignore[no-untyped-def]
    rating = None
    if tmdb_meta is not None and getattr(tmdb_meta, "score", None) is not None:
        rating = tmdb_meta.score
    elif getattr(local_meta_final, "community_rating", None) is not None:
        rating = local_meta_final.community_rating

    meta_parts: List[str] = [year_str, region_bucket_ui]
    if resolution:
        meta_parts.append(resolution)
    if rating is not None:
        try:
            meta_parts.append(f"⭐{float(rating):.1f}")
        except (ValueError, TypeError):
            pass
    return " · ".join([part for part in meta_parts if part])


def _build_detail_url(*, is_adult: bool, nfo_meta, local_meta_final, item, item_raw: Dict[str, Any], tmdb_meta) -> str | None:  # type: ignore[no-untyped-def]
    settings = get_settings()
    detail_url = None
    if is_adult:
        if nfo_meta is not None and getattr(nfo_meta, "website", None):
            detail_url = str(nfo_meta.website)
        if not detail_url:
            try:
                code = getattr(local_meta_final, "code", None) or (getattr(nfo_meta, "code", None) if nfo_meta is not None else None)
            except (AttributeError, TypeError):
                code = None
            base = getattr(settings, "ADULT_DETAIL_BASE_URL", None)
            if base and code:
                base_s = str(base)
                detail_url = base_s.format(code=code) if "{code}" in base_s else base_s.rstrip("/") + "/" + str(code)
        if detail_url and "emby" in str(detail_url).lower():
            return None
        return detail_url

    if tmdb_meta is not None and getattr(tmdb_meta, "tmdb_id", None) is not None:
        try:
            item_type = str(getattr(item, "Type", "") or "").strip().lower()
        except (AttributeError, TypeError):
            item_type = ""
        try:
            media_type = str(getattr(local_meta_final, "media_type", "") or "").strip().lower()
        except (AttributeError, TypeError):
            media_type = ""
        tv_like = {"episode", "series", "season", "tv"}
        tmdb_type = "tv" if (item_type in tv_like or media_type in tv_like) else "movie"
        return get_tmdb_detail_url(tmdb_type, tmdb_meta.tmdb_id)

    try:
        raw_url = item_raw.get("Url") or item_raw.get("url") if isinstance(item_raw, dict) else None
    except (AttributeError, TypeError, KeyError):
        raw_url = None
    return str(raw_url) if raw_url else None


def _build_origin_fields(*, payload: Dict[str, Any], item: EmbyItem, local_meta_final, is_adult: bool) -> tuple[str, str, str, str, str]:  # type: ignore[no-untyped-def]
    try:
        event = str(payload.get("Event") or payload.get("event") or "").strip()
    except (AttributeError, TypeError, KeyError):
        event = ""
    try:
        library_id = str(payload.get("LibraryId") or payload.get("libraryId") or "").strip()
    except (AttributeError, TypeError, KeyError):
        library_id = ""
    try:
        item_id = str(getattr(item, "Id", "") or "").strip()
    except (AttributeError, TypeError):
        item_id = ""
    item_path = str(getattr(local_meta_final, "path", None) or getattr(item, "Path", None) or "")
    media_key = _build_media_key(payload=payload, item=item, path=item_path, is_adult=is_adult)
    return event, library_id, item_id, item_path, media_key


def build_content(ctx: CoversResolvedContext) -> NotificationContent:
    """build_content: final formatting and NotificationContent construction.

    Goal: keep v10/v48 UI behavior (display_title, meta line, detail_url) while
    enabling step-wise unit tests.
    """

    local_meta_final = ctx.local_meta_final
    payload = ctx.payload or {}
    item = ctx.item
    item_raw = ctx.item_raw
    tmdb_meta = ctx.tmdb_meta
    mediainfo = ctx.mediainfo
    nfo_meta = ctx.nfo_meta

    text = ctx.text
    poster_path = ctx.poster_path
    poster_url = ctx.poster_url
    fanart_path = ctx.fanart_path
    fanart_url = ctx.fanart_url
    is_adult = ctx.is_adult
    library_name = ctx.library_name

    # ===== UI 展示字段（保持 v10 逻辑） =====
    display_title = _build_display_title(
        local_meta_final=local_meta_final,
        item=item,
        is_adult=is_adult,
        nfo_meta=nfo_meta,
    )

    # 年份
    year = getattr(local_meta_final, "year", None)
    if not year and tmdb_meta is not None:
        year = tmdb_meta.year
    year_str = str(year) if year else "未知年份"

    # 地区桶
    region_bucket_ui = getattr(local_meta_final, "region_bucket", None) or "未知地区"

    # 分辨率（字符串）：优先 enrich 阶段计算的 local_meta.resolution；兜底再按 v10 逻辑算一次
    resolution = _resolve_resolution(local_meta_final, mediainfo, item_raw)

    # 评分
    if is_adult:
        display_meta_line = _build_adult_meta_line(year_str, region_bucket_ui, resolution, nfo_meta)
    else:
        display_meta_line = _build_non_adult_meta_line(
            year_str=year_str,
            region_bucket_ui=region_bucket_ui,
            resolution=resolution,
            tmdb_meta=tmdb_meta,
            local_meta_final=local_meta_final,
        )

    # 详情链接（保持 v10 逻辑）
    detail_url = _build_detail_url(
        is_adult=is_adult,
        nfo_meta=nfo_meta,
        local_meta_final=local_meta_final,
        item=item,
        item_raw=item_raw,
        tmdb_meta=tmdb_meta,
    )

    # Attach origin identifiers for downstream dedup / UI.
    event, library_id, item_id, item_path0, media_key = _build_origin_fields(
        payload=payload,
        item=item,
        local_meta_final=local_meta_final,
        is_adult=is_adult,
    )

    return NotificationJob(
        source_event=ctx.source_event,
        text=text,
        cover_url=poster_url,
        poster_url=poster_url,
        poster_path=poster_path,
        fanart_path=fanart_path,
        fanart_url=fanart_url,
        is_adult=is_adult,
        event=event or None,
        library_id=library_id or None,
        item_id=item_id or None,
        item_path=item_path0 or None,
        media_key=media_key or None,
        media_type=local_meta_final.media_type,
        series_name=getattr(local_meta_final, "series_name", None),
        series_id=getattr(local_meta_final, "series_id", None),
        episode_name=getattr(local_meta_final, "episode_name", None),
        season_number=local_meta_final.season_number,
        episode_number=local_meta_final.episode_number,
        library_name=library_name,
        display_title=display_title,
        display_meta_line=display_meta_line,
        detail_url=detail_url,
    )
