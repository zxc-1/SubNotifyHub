from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from core.cache import TTLCache
from core.logging import get_biz_logger
from domain.models import EmbyItem, LocalMeta, TmdbMeta
from ports.app_context import get_ctx_optional
from ports.tmdb import TmdbGateway
from settings.runtime import get_settings
from settings.urls import get_tmdb_image_url

from ..metrics import metrics

biz = get_biz_logger(__name__)

CacheKey = Tuple[str, str]  # ("id" or "search", key)


_tmdb_cache: Optional[TTLCache[CacheKey, Dict[str, Any]]] = None
_tmdb_cache_params: Tuple[int, int] = (0, 0)


_logged_tmdb_gateway_missing: bool = False


def _warn_tmdb_gateway_missing_once(action: str) -> None:
    """Warn once (then detail) when TMDB gateway is missing to avoid log spam."""
    global _logged_tmdb_gateway_missing
    if _logged_tmdb_gateway_missing:
        biz.detail("⚠️ TMDB 网关不可用（已提示过），本次将继续跳过", 动作=action)
        return
    _logged_tmdb_gateway_missing = True
    biz.warn(
        "⚠️ TMDB 已跳过：ctx.tmdb_gateway 不可用，无法访问 TMDB API。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议检查 TMDB 网关注入、API Key、以及网络/代理配置。",
        动作=action,
        reason="missing_tmdb_gateway",
    )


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
        biz.warn(
            "⚠️ TMDB 缓存配置无效：TMDB_CACHE_TTL 不是整数，将使用默认值 3600 秒。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议修正环境变量/配置后重启或热重载。",
            配置项="TMDB_CACHE_TTL",
            原值=repr(getattr(s, "TMDB_CACHE_TTL", None)),
            默认值=3600,
            exc_info=True,
        )
        ttl = 3600
    try:
        max_size = int(s.TMDB_CACHE_MAX_SIZE)
    except Exception:
        biz.warn(
            "⚠️ TMDB 缓存配置无效：TMDB_CACHE_MAX_SIZE 不是整数，将使用默认值 512。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议修正环境变量/配置后重启或热重载。",
            配置项="TMDB_CACHE_MAX_SIZE",
            原值=repr(getattr(s, "TMDB_CACHE_MAX_SIZE", None)),
            默认值=512,
            exc_info=True,
        )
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
        biz.warn(
            "⚠️ TMDB 网关读取失败：无法从 ctx 获取 tmdb_gateway，将跳过 TMDB 请求。建议检查 app_context 初始化顺序与网关注入逻辑。",
            原因="get_tmdb_gateway_failed",
            exc_info=True,
        )
        return None


async def _tmdb_fetch_detail(media_type: str, tmdb_id: int | str, *, append_to_response: str | None = None) -> Optional[Dict[str, Any]]:
    """TMDB detail via semantic port."""
    gw = _get_tmdb_gateway()
    if gw is None:
        _warn_tmdb_gateway_missing_once("fetch_detail")
        return None
    try:
        return await gw.fetch_detail(media_type, tmdb_id, append_to_response=append_to_response)
    except Exception as exc:
        biz.fail(
            "❌ TMDB 请求失败：fetch_detail 调用异常，将降级为未匹配并继续后续流程。建议检查 TMDB 网络/代理、API Key、以及超时配置。",
            media_type=media_type,
            tmdb_id=tmdb_id,
            错误=str(exc),
            exc_info=True,
        )
        try:
            metrics.inc("external_error_total", labels={"service": "tmdb"})
        except Exception as e:
            biz.warn_once("⚠️ 记录 TMDB 错误指标失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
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
        _warn_tmdb_gateway_missing_once("search")
        return None
    try:
        # For TV, prefer first_air_date_year; for movies, use year.
        first_air_date_year = year if str(media_type).lower() == "tv" else None
        data = await gw.search(media_type, query=query, year=year, first_air_date_year=first_air_date_year)
        if (not (data or {}).get("results")) and str(media_type).lower() == "tv" and year and tv_year_fallback:
            data = await gw.search("tv", query=query)
        return data
    except Exception as exc:
        biz.fail(
            "❌ TMDB 请求失败：search 调用异常，将降级为未匹配并继续后续流程。建议检查 TMDB 网络/代理、API Key、以及超时配置。",
            media_type=media_type,
            query=query,
            错误=str(exc),
            exc_info=True,
        )
        try:
            metrics.inc("external_error_total", labels={"service": "tmdb"})
        except Exception as e:
            biz.warn_once("⚠️ 记录 TMDB 错误指标失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            pass
        return None


def _media_type_from_item(item: EmbyItem) -> str:
    try:
        t = str(getattr(item, "Type", "") or "").lower()
    except Exception as e:
        biz.warn_once("⚠️ 获取 item.Type 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        t = ""
    return "movie" if t == "movie" else "tv"


def _tmdb_cache_namespace() -> str:
    settings = get_settings()
    lang = str(getattr(settings, "TMDB_LANGUAGE", "") or "").strip()
    region = str(getattr(settings, "TMDB_REGION", "") or "").strip()
    return f"{lang}:{region}" if (lang or region) else "default"


def _tmdb_append_to_response() -> str:
    append_detail = "credits,external_ids"
    try:
        if bool(getattr(get_settings(), "TMDB_BACKDROP_FROM_IMAGES_ENABLED", True)):
            append_detail += ",images"
    except Exception as e:
        biz.warn_once(
            "⚠️ TMDB 配置读取失败：无法判断 TMDB_BACKDROP_FROM_IMAGES_ENABLED，将使用默认行为（开启 images 兜底）。建议：如需排查请查看 traceback。",
            exc=e,
        )
        append_detail += ",images"
    return append_detail


async def _fetch_tmdb_by_id(media_type: str, tmdb_id: Any, *, cache_ns: str, append_detail: str) -> Optional[TmdbMeta]:
    key: CacheKey = ("id", f"{cache_ns}:{media_type}:{tmdb_id}")
    cache = _get_tmdb_cache()
    cached = cache.get(key)
    if cached:
        return TmdbMeta(**cached)

    data = await _tmdb_fetch_detail(media_type, tmdb_id, append_to_response=append_detail)
    if not data:
        return None
    meta = _to_tmdb_meta(data, media_type)
    cache.set(key, meta.model_dump())
    return meta


def _tmdb_search_title(item: EmbyItem, local: LocalMeta, media_type: str) -> str:
    if media_type == "tv" and getattr(local, "series_name", None):
        return str(local.series_name)
    return str(local.title or item.Name)


def _tmdb_search_year(item: EmbyItem, local: LocalMeta) -> Optional[int]:
    year = local.year or item.ProductionYear
    try:
        return int(year) if year is not None else None
    except Exception as e:
        biz.warn_once("⚠️ 解析年份失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return None


async def _search_tmdb_meta(media_type: str, search_title: str, year: Optional[int], *, cache_ns: str, append_detail: str) -> Optional[TmdbMeta]:
    search_key: CacheKey = ("search", f"{cache_ns}:{media_type}:{search_title}:{year or ''}")
    cache = _get_tmdb_cache()
    cached = cache.get(search_key)
    if cached:
        return TmdbMeta(**cached)

    data = await _tmdb_search(media_type, query=search_title, year=year, tv_year_fallback=bool(getattr(get_settings(), "TMDB_TV_YEAR_FALLBACK", True)))
    best = _pick_best_tmdb_candidate((data or {}).get("results") or [], year)
    if not best:
        return None
    detail = await _tmdb_fetch_detail(media_type, best.get("id"), append_to_response=append_detail)
    meta = _to_tmdb_meta(detail or best, media_type)
    cache.set(search_key, meta.model_dump())
    return meta


async def fetch_tmdb_for(item: EmbyItem, local: LocalMeta) -> Optional[TmdbMeta]:
    """先按 tmdb_id / imdb_id 查询，不行再按 title+year 搜索。"""
    media_type = _media_type_from_item(item)
    append_detail = _tmdb_append_to_response()
    cache_ns = _tmdb_cache_namespace()

    if local.tmdb_id:
        meta = await _fetch_tmdb_by_id(media_type, local.tmdb_id, cache_ns=cache_ns, append_detail=append_detail)
        if meta:
            return meta

    search_title = _tmdb_search_title(item, local, media_type)
    year = _tmdb_search_year(item, local)
    return await _search_tmdb_meta(media_type, search_title, year, cache_ns=cache_ns, append_detail=append_detail)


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


def _tmdb_release_fields(raw: Dict[str, Any]) -> tuple[Optional[datetime], Optional[int]]:
    date_str = raw.get("release_date") or raw.get("first_air_date")
    year = int(date_str[:4]) if date_str else None
    if not date_str:
        return None, year
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc), year
    except ValueError:
        return None, year


def _backdrop_images_enabled() -> bool:
    try:
        return bool(getattr(get_settings(), "TMDB_BACKDROP_FROM_IMAGES_ENABLED", True))
    except Exception as e:
        biz.warn_once("⚠️ TMDB 配置读取失败：无法读取 TMDB_BACKDROP_FROM_IMAGES_ENABLED，将默认开启 images 兜底。建议：如需排查请查看 traceback。", exc=e)
        return True


def _backdrop_score(backdrop: dict) -> tuple[int, float, int]:
    try:
        vote_count = int(backdrop.get("vote_count") or 0)
    except Exception:
        vote_count = 0
    try:
        vote_avg = float(backdrop.get("vote_average") or 0.0)
    except Exception:
        vote_avg = 0.0
    try:
        width = int(backdrop.get("width") or 0)
    except Exception:
        width = 0
    return vote_count, vote_avg, width


def _fallback_backdrop_path(raw: Dict[str, Any]) -> Optional[str]:
    if not _backdrop_images_enabled():
        return None
    best_fp: Optional[str] = None
    best_score: tuple[int, float, int] = (-1, -1.0, -1)
    for backdrop in (raw.get("images") or {}).get("backdrops") or []:
        if not isinstance(backdrop, dict) or not isinstance(backdrop.get("file_path"), str):
            continue
        score = _backdrop_score(backdrop)
        if score > best_score:
            best_score = score
            best_fp = backdrop.get("file_path")
    if best_fp:
        biz.detail(
            "ℹ️ TMDB Backdrop 兜底命中：detail.backdrop_path 为空，已从 images.backdrops 选择候选并继续。",
            选择来源="images.backdrops",
            file_path=best_fp,
            score=str(best_score),
        )
    return best_fp


def _tmdb_list_field(raw: Dict[str, Any], key: str, value_key: str) -> list[Any]:
    return [item.get(value_key) for item in raw.get(key) or [] if item.get(value_key)]


def _tmdb_imdb_id(raw: Dict[str, Any]) -> Any:
    imdb_id = raw.get("imdb_id")
    if imdb_id:
        return imdb_id
    return (raw.get("external_ids") or {}).get("imdb_id")


def _to_tmdb_meta(raw: Dict[str, Any], media_type: str) -> TmdbMeta:
    title = raw.get("title") or raw.get("name")
    original_title = raw.get("original_title") or raw.get("original_name")
    release_dt, year = _tmdb_release_fields(raw)
    poster_path = raw.get("poster_path")
    backdrop_path = raw.get("backdrop_path") or _fallback_backdrop_path(raw)

    return TmdbMeta(
        tmdb_id=raw.get("id"),
        imdb_id=_tmdb_imdb_id(raw),
        original_title=original_title,
        title=title,
        overview=raw.get("overview"),
        poster_url=get_tmdb_image_url(poster_path) if poster_path else None,
        backdrop_url=get_tmdb_image_url(backdrop_path) if backdrop_path else None,
        score=raw.get("vote_average"),
        vote_count=raw.get("vote_count"),
        genres=_tmdb_list_field(raw, "genres", "name"),
        spoken_languages=_tmdb_list_field(raw, "spoken_languages", "iso_639_1"),
        origin_countries=[country for country in (raw.get("origin_country") or []) if country],
        production_countries=raw.get("production_countries") or [],
        release_date=release_dt,
        year=year,
        raw=raw,
    )
