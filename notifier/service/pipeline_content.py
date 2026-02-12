from __future__ import annotations

from core.logging import get_biz_logger
import re
from typing import Any, Dict, List, Optional

from domain.events import CoversResolvedContext, NotificationJob

from settings.runtime import get_settings
from settings.urls import get_tmdb_detail_url
from notifier.errors import categorize_exc
from notifier.service.process_utils import _guess_resolution_from_item_raw, _guess_resolution_from_path
from notifier.models import EmbyItem
from core.media_identity import build_media_sig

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

    # 标题：普通 = 剧名/电影名；成人 = 🔞 番号 标题
    if is_adult:
        code = getattr(local_meta_final, "code", None)
        if not code and nfo_meta is not None:
            code = getattr(nfo_meta, "code", None)
        title_for_display = getattr(local_meta_final, "title", None) or item.Name
        if code:
            title_for_display = _strip_duplicate_code_prefix(str(title_for_display), str(code))
        display_title = f"🔞 {code} {title_for_display}" if code else f"🔞 {title_for_display}"
    else:
        title_for_display = getattr(local_meta_final, "title", None) or item.Name
        media_type = getattr(local_meta_final, "media_type", None) or item.Type
        series_name = getattr(local_meta_final, "series_name", None)
        if media_type in ("Episode", "Season") and series_name:
            s = local_meta_final.season_number or 0
            e = local_meta_final.episode_number or 0
            if s and e:
                display_title = f"{series_name} S{s:02d}E{e:02d}"
            else:
                display_title = series_name
        else:
            display_title = title_for_display

    # 年份
    year = getattr(local_meta_final, "year", None)
    if not year and tmdb_meta is not None:
        year = tmdb_meta.year
    year_str = str(year) if year else "未知年份"

    # 地区桶
    region_bucket_ui = getattr(local_meta_final, "region_bucket", None) or "未知地区"

    # 分辨率（字符串）：优先 enrich 阶段计算的 local_meta.resolution；兜底再按 v10 逻辑算一次
    resolution = getattr(local_meta_final, "resolution", None)
    if not resolution:
        h = None
        if mediainfo is not None and getattr(mediainfo, "video", None) is not None:
            try:
                h = mediainfo.video.height
            except (AttributeError, TypeError):
                h = None
        if h is None:
            h = _guess_resolution_from_item_raw(item_raw)
        if h is None:
            try:
                if getattr(local_meta_final, "path", None):
                    h = _guess_resolution_from_path(str(local_meta_final.path))
            except (ValueError, TypeError, OSError):
                h = None
        if h is not None:
            try:
                if h >= 2000:
                    resolution = "4K"
                elif h >= 1000:
                    resolution = "1080p"
                else:
                    resolution = f"{h}p"
            except (ValueError, TypeError):
                resolution = None

    # 评分
    if is_adult:
        score_L = None  # local, 10
        score_C = None  # critic, 100
        score_J = None  # jav..., 5
        if nfo_meta is not None and getattr(nfo_meta, "ratings", None):
            try:
                for r in nfo_meta.ratings:
                    name = (r.source or "").lower()
                    if name in ("local",) and score_L is None:
                        score_L = (r.value, r.max_value or 10.0)
                    elif name in ("critic",) and score_C is None:
                        score_C = (r.value, r.max_value or 100.0)
                    elif "jav" in name and score_J is None:
                        score_J = (r.value, r.max_value or 5.0)
            except (AttributeError, TypeError, ValueError) as exc:
                biz.detail(f"解析 NFO ratings 失败 - 原因={type(exc).__name__}")

        def _fmt_rating(prefix: str, rating_tuple):
            if not rating_tuple:
                return None
            v, max_v = rating_tuple
            max_v = max_v or 10.0
            max_str = str(int(max_v)) if float(max_v).is_integer() else f"{max_v:g}"
            return f"{prefix} {v:.1f}/{max_str}"

        rating_parts: List[str] = []
        for part in (_fmt_rating("Ⓛ", score_L), _fmt_rating("Ⓒ", score_C), _fmt_rating("Ⓙ", score_J)):
            if part:
                rating_parts.append(part)

        meta_parts: List[str] = [year_str, region_bucket_ui]
        if resolution:
            meta_parts.append(resolution)
        if rating_parts:
            meta_parts.append("📊 " + " · ".join(rating_parts))
        display_meta_line = " · ".join([p for p in meta_parts if p])
    else:
        rating = None
        if tmdb_meta is not None and getattr(tmdb_meta, "score", None) is not None:
            rating = tmdb_meta.score
        elif getattr(local_meta_final, "community_rating", None) is not None:
            rating = local_meta_final.community_rating

        # 非成人：仅展示社区评分（⭐），不展示 NFO 多源评分（Ⓛ/Ⓒ）

        meta_parts: List[str] = [year_str, region_bucket_ui]
        if resolution:
            meta_parts.append(resolution)
        if rating is not None:
            try:
                meta_parts.append(f"⭐{float(rating):.1f}")
            except (ValueError, TypeError):
                pass
        display_meta_line = " · ".join([p for p in meta_parts if p])

    # 详情链接（保持 v10 逻辑）
    s = get_settings()
    detail_url = None
    if is_adult:
        if nfo_meta is not None and getattr(nfo_meta, "website", None):
            detail_url = str(getattr(nfo_meta, "website"))

        if not detail_url:
            code = None
            try:
                code = getattr(local_meta_final, "code", None) or (
                    getattr(nfo_meta, "code", None) if nfo_meta is not None else None
                )
            except (AttributeError, TypeError):
                code = None
            base = getattr(s, "ADULT_DETAIL_BASE_URL", None)
            if base and code:
                base_s = str(base)
                if "{code}" in base_s:
                    detail_url = base_s.format(code=code)
                else:
                    detail_url = base_s.rstrip("/") + "/" + str(code)

        # 不回退到 Emby 内链
        if detail_url and "emby" in str(detail_url).lower():
            detail_url = None
    else:
        if tmdb_meta is not None and getattr(tmdb_meta, "tmdb_id", None) is not None:
            # Emby may send Season events; treat episode/series/season (and any tv-ish local meta)
            # as TMDB /tv/{id}. Fallback to /movie/{id}.
            try:
                it = str(getattr(item, "Type", "") or "").strip().lower()
            except (AttributeError, TypeError):
                it = ""
            try:
                mt = str(getattr(local_meta_final, "media_type", "") or "").strip().lower()
            except (AttributeError, TypeError):
                mt = ""

            tv_like = {"episode", "series", "season", "tv"}
            tmdb_type = "tv" if (it in tv_like or mt in tv_like) else "movie"
            detail_url = get_tmdb_detail_url(tmdb_type, tmdb_meta.tmdb_id)

        if not detail_url:
            try:
                raw_url = None
                if isinstance(item_raw, dict):
                    raw_url = item_raw.get('Url') or item_raw.get('url')
                if raw_url:
                    detail_url = str(raw_url)
            except (AttributeError, TypeError, KeyError):
                pass

    # Attach origin identifiers for downstream dedup / UI.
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
    item_path0 = str(getattr(local_meta_final, "path", None) or getattr(item, "Path", None) or "")
    media_key = _build_media_key(payload=payload, item=item, path=item_path0, is_adult=is_adult)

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
