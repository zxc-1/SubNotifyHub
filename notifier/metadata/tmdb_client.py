from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from core.cache import TTLCache
from core.logging import get_biz_logger

from ports.app_context import get_ctx_optional
from ports.tmdb import TmdbGateway
from settings.urls import get_tmdb_image_url

from settings.runtime import get_settings
from ..models import EmbyItem, LocalMeta, TmdbMeta
from ..metrics import metrics

biz = get_biz_logger(__name__)

CacheKey = Tuple[str, str]  # ("id" or "search", key)


_tmdb_cache: Optional[TTLCache[CacheKey, Dict[str, Any]]] = None
_tmdb_cache_params: Tuple[int, int] = (0, 0)


def _get_tmdb_cache() -> TTLCache[CacheKey, Dict[str, Any]]:
    """Get (and hot-update) the TMDB cache.

    Avoids calling get_settings() at import-time so that importing this module stays side-effect free.
    Also keeps cache TTL/max-size in sync with admin hot-reload.
    """
    global _tmdb_cache, _tmdb_cache_params
    s = get_settings()
    try:
        ttl = int(s.TMDB_CACHE_TTL)
    except Exception:
        biz.detail("⚠️ 解析 TMDB_CACHE_TTL 失败", exc_info=True)
        ttl = 3600
    try:
        max_size = int(s.TMDB_CACHE_MAX_SIZE)
    except Exception:
        biz.detail("⚠️ 解析 TMDB_CACHE_MAX_SIZE 失败", exc_info=True)
        max_size = 512
    params = (ttl, max_size)

    if _tmdb_cache is None or params != _tmdb_cache_params:
        # Re-create the cache so TTL/maxsize changes are applied cleanly.
        _tmdb_cache = TTLCache(maxsize=max_size, default_ttl=ttl)
        _tmdb_cache_params = params
    return _tmdb_cache


def _get_tmdb_gateway() -> TmdbGateway | None:
    ctx = get_ctx_optional()
    if ctx is None:
        return None
    try:
        return getattr(ctx, "tmdb_gateway", None)
    except Exception:
        biz.detail("⚠️ 获取 ctx.tmdb_gateway 失败", exc_info=True)
        return None


async def _tmdb_fetch_detail(media_type: str, tmdb_id: int | str, *, append_to_response: str | None = None) -> Optional[Dict[str, Any]]:
    """TMDB detail via semantic port."""
    gw = _get_tmdb_gateway()
    if gw is None:
        biz.detail("⚠️ ctx.tmdb_gateway 不可用，跳过 fetch_detail")
        return None
    try:
        return await gw.fetch_detail(media_type, tmdb_id, append_to_response=append_to_response)
    except Exception as exc:
        biz.fail("❌ TMDB fetch_detail 失败", media_type=media_type, tmdb_id=tmdb_id, 错误=str(exc), exc_info=True)
        try:
            metrics.inc("external_error_total", labels={"service": "tmdb"})
        except Exception:
            biz.detail("⚠️ 记录 TMDB 错误指标失败", exc_info=True)
            pass
        return None


async def _tmdb_search(
    media_type: str,
    *,
    query: str,
    year: Optional[int] = None,
    tv_year_fallback: bool = True,
) -> Optional[Dict[str, Any]]:
    """TMDB search via semantic port."""
    gw = _get_tmdb_gateway()
    if gw is None:
        biz.detail("⚠️ ctx.tmdb_gateway 不可用，跳过 search")
        return None
    try:
        # For TV, prefer first_air_date_year; for movies, use year.
        first_air_date_year = year if str(media_type).lower() == "tv" else None
        data = await gw.search(media_type, query=query, year=year, first_air_date_year=first_air_date_year)
        if (not (data or {}).get("results")) and str(media_type).lower() == "tv" and year and tv_year_fallback:
            data = await gw.search("tv", query=query)
        return data
    except Exception as exc:
        biz.fail("❌ TMDB search 失败", media_type=media_type, query=query, 错误=str(exc), exc_info=True)
        try:
            metrics.inc("external_error_total", labels={"service": "tmdb"})
        except Exception:
            biz.detail("⚠️ 记录 TMDB 错误指标失败", exc_info=True)
            pass
        return None


def _media_type_from_item(item: EmbyItem) -> str:
    try:
        t = str(getattr(item, "Type", "") or "").lower()
    except Exception:
        biz.detail("⚠️ 获取 item.Type 失败", exc_info=True)
        t = ""
    return "movie" if t == "movie" else "tv"


async def fetch_tmdb_for(item: EmbyItem, local: LocalMeta) -> Optional[TmdbMeta]:
    """
    先按 tmdb_id / imdb_id 查询，不行再按 title+year 搜索。
    """
    media_type = _media_type_from_item(item)

    s = get_settings()
    lang = str(getattr(s, 'TMDB_LANGUAGE', '') or '').strip()
    region = str(getattr(s, 'TMDB_REGION', '') or '').strip()
    cache_ns = f"{lang}:{region}" if (lang or region) else "default"

    # 1. 通过 tmdb_id
    if local.tmdb_id:
        key: CacheKey = ("id", f"{cache_ns}:{media_type}:{local.tmdb_id}")
        cache = _get_tmdb_cache()
        cached = cache.get(key)
        if cached:
            return TmdbMeta(**cached)

        data = await _tmdb_fetch_detail(
            media_type,
            local.tmdb_id,
            append_to_response="credits,external_ids",
        )

        if data:
            meta = _to_tmdb_meta(data, media_type)
            cache.set(key, meta.model_dump())
            return meta

    # 2. 搜索
    # 默认用本地标题；对于剧集 / 集数，优先用剧集名（SeriesName）去搜 TMDB
    search_title = local.title or item.Name
    if media_type == "tv":
        series_name = getattr(local, "series_name", None)
        if series_name:
            search_title = series_name

    year = local.year or item.ProductionYear
    try:
        year_i: Optional[int] = int(year) if year is not None else None
    except Exception:
        biz.detail("⚠️ 解析年份失败", exc_info=True)
        year_i = None
    search_key: CacheKey = ("search", f"{cache_ns}:{media_type}:{search_title}:{year_i or ''}")
    cache = _get_tmdb_cache()
    cached = cache.get(search_key)
    if cached:
        return TmdbMeta(**cached)

    data = await _tmdb_search(
        media_type,
        query=search_title,
        year=year_i,
        tv_year_fallback=bool(getattr(s, "TMDB_TV_YEAR_FALLBACK", True)),
    )
    results = (data or {}).get("results") or []

    if not results:
        return None

    best = _pick_best_tmdb_candidate(results, year_i)
    if not best:
        return None

    # 再查详情拿更完整信息
    tmdb_id = best.get("id")
    detail = await _tmdb_fetch_detail(
        media_type,
        tmdb_id,
        append_to_response="credits,external_ids",
    )
    if not detail:
        detail = best

    meta = _to_tmdb_meta(detail, media_type)
    cache.set(search_key, meta.model_dump())
    return meta

def _pick_best_tmdb_candidate(results: list[Dict[str, Any]], year: Optional[int]) -> Optional[Dict[str, Any]]:
    """
    从 TMDB 搜索结果里挑一个“最合适”的：
    - 有年份时优先年份接近的
    - 在此基础上按 vote_count / popularity 排序
    """
    if not results:
        return None

    def _safe_year(item: Dict[str, Any]) -> Optional[int]:
        date_str = item.get("release_date") or item.get("first_air_date")
        if not date_str or not isinstance(date_str, str) or len(date_str) < 4:
            return None
        try:
            return int(date_str[:4])
        except ValueError:
            return None

    if year:
        def _score(item: Dict[str, Any]) -> tuple:
            item_year = _safe_year(item)
            gap = abs(item_year - year) if item_year is not None else 9999
            votes = item.get("vote_count") or 0
            pop = item.get("popularity") or 0.0
            return (gap, -int(votes), -float(pop))
        return min(results, key=_score)

    def _score_no_year(item: Dict[str, Any]) -> tuple:
        votes = item.get("vote_count") or 0
        pop = item.get("popularity") or 0.0
        return (-int(votes), -float(pop))

    return sorted(results, key=_score_no_year)[0]

def _to_tmdb_meta(raw: Dict[str, Any], media_type: str) -> TmdbMeta:
    title = raw.get("title") or raw.get("name")
    original_title = raw.get("original_title") or raw.get("original_name")
    overview = raw.get("overview")
    date_str = raw.get("release_date") or raw.get("first_air_date")
    year = int(date_str[:4]) if date_str else None
    release_dt = None
    if date_str:
        try:
            release_dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            # 个别条目可能只有年份或非法日期，忽略解析错误
            release_dt = None

    poster_path = raw.get("poster_path")
    backdrop_path = raw.get("backdrop_path")
    poster_url = get_tmdb_image_url(poster_path) if poster_path else None
    backdrop_url = get_tmdb_image_url(backdrop_path) if backdrop_path else None

    genres = [g.get("name") for g in raw.get("genres") or [] if g.get("name")]
    spoken_languages = [
        l.get("iso_639_1")
        for l in raw.get("spoken_languages") or []
        if l.get("iso_639_1")
    ]

    # 地区信息：origin_country / production_countries
    origin_countries = [c for c in (raw.get("origin_country") or []) if c]
    production_countries = raw.get("production_countries") or []
		
    # ⭐ 先尝试顶层 imdb_id，再看 external_ids.imdb_id
    imdb_id = raw.get("imdb_id")
    if not imdb_id:
        external_ids = raw.get("external_ids") or {}
        imdb_id = external_ids.get("imdb_id")

    return TmdbMeta(
        tmdb_id=raw.get("id"),
        imdb_id=imdb_id,
        original_title=original_title,
        title=title,
        overview=overview,
        poster_url=poster_url,
        backdrop_url=backdrop_url,
        score=raw.get("vote_average"),
        vote_count=raw.get("vote_count"),
        genres=genres,
        spoken_languages=spoken_languages,
        origin_countries=origin_countries,
        production_countries=production_countries,
        release_date=release_dt,
        year=year,
        raw=raw,
    )
