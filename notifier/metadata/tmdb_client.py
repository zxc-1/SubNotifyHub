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


def _settings_bool(value: object, *, default: bool = True) -> bool:
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        return bool(default)
    if value is None:
        return bool(default)
    return bool(value)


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


async def fetch_tmdb_poster_by_id(media_type: str, tmdb_id: int | str) -> Optional[str]:
    """Resolve one poster URL by TMDB id, sharing the normal metadata cache."""
    normalized_type = "movie" if str(media_type or "").lower() == "movie" else "tv"
    normalized_id = str(tmdb_id or "").strip()
    if not normalized_id:
        return None

    s = get_settings()
    lang = str(getattr(s, "TMDB_LANGUAGE", "") or "").strip()
    region = str(getattr(s, "TMDB_REGION", "") or "").strip()
    cache_ns = f"{lang}:{region}" if (lang or region) else "default"
    key: CacheKey = ("id", f"{cache_ns}:{normalized_type}:{normalized_id}")
    cache = _get_tmdb_cache()
    cached = cache.get(key)
    if cached:
        return str(cached.get("poster_url") or "") or None

    data = await _tmdb_fetch_detail(normalized_type, normalized_id)
    if not data:
        return None
    meta = _to_tmdb_meta(data, normalized_type)
    cache.set(key, meta.model_dump())
    return meta.poster_url


async def fetch_tmdb_meta_by_id(media_type: str, tmdb_id: int | str) -> Optional[TmdbMeta]:
    """按 (类型, TMDB id) 取一条精简元数据（标题 / 年份 / 评分 / 海报 / 背景图），供展示层反查用。

    - 只按给定类型查一次，不跨类型兜底：movie 与 tv 是两套 id 空间，兜底顺序由调用方决定。
    - 不写共享 TMDB 元数据缓存：那份缓存由通知链路按 ("id", ...) 键写入带 credits / external_ids 的完整详情，
      精简结果写进去会覆盖它，导致之后的通知缺字段；调用方自行缓存最终结果。
    - TMDB 返回空标题视为未找到。
    """
    normalized_type = str(media_type or "").strip().lower()
    if normalized_type not in {"movie", "tv"}:
        raise ValueError(f"unsupported TMDB media_type: {media_type!r}")
    normalized_id = str(tmdb_id if tmdb_id is not None else "").strip()
    if not normalized_id.isdecimal() or int(normalized_id) <= 0:
        return None

    data = await _tmdb_fetch_detail(normalized_type, normalized_id)
    if not data:
        return None
    meta = _to_tmdb_meta(data, normalized_type)
    if not str(meta.title or "").strip():
        return None
    return meta


def _media_type_from_item(item: EmbyItem) -> str:
    try:
        t = str(getattr(item, "Type", "") or "").lower()
    except Exception as e:
        biz.warn_once("⚠️ 获取 item.Type 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        t = ""
    return "movie" if t == "movie" else "tv"


async def fetch_tmdb_for(item: EmbyItem, local: LocalMeta) -> Optional[TmdbMeta]:  # noqa: C901  # modularity: ignore
    """
    先按 tmdb_id / imdb_id 查询，不行再按 title+year 搜索。
    """
    media_type = _media_type_from_item(item)

    s = get_settings()
    lang = str(getattr(s, "TMDB_LANGUAGE", "") or "").strip()
    region = str(getattr(s, "TMDB_REGION", "") or "").strip()
    cache_ns = f"{lang}:{region}" if (lang or region) else "default"

    # Decide whether to include images in detail response (for backdrop fallback).
    append_detail = "credits,external_ids"
    try:
        if _settings_bool(getattr(s, "TMDB_BACKDROP_FROM_IMAGES_ENABLED", True), default=True):
            append_detail = append_detail + ",images"
    except Exception as e:
        biz.warn_once(
            "⚠️ TMDB 配置读取失败：无法判断 TMDB_BACKDROP_FROM_IMAGES_ENABLED，将使用默认行为（开启 images 兜底）。建议：如需排查请查看 traceback。", exc=e
        )
        append_detail = append_detail + ",images"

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
            append_to_response=append_detail,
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
    except Exception as e:
        biz.warn_once("⚠️ 解析年份失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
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
        tv_year_fallback=_settings_bool(getattr(s, "TMDB_TV_YEAR_FALLBACK", True), default=True),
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
        append_to_response=append_detail,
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

    def _safe_int(value: Any) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    def _safe_float(value: Any) -> float:
        try:
            return float(value or 0.0)
        except (TypeError, ValueError):
            return 0.0

    if year:

        def _score(item: Dict[str, Any]) -> tuple:
            item_year = _safe_year(item)
            gap = abs(item_year - year) if item_year is not None else 9999
            votes = _safe_int(item.get("vote_count"))
            pop = _safe_float(item.get("popularity"))
            return (gap, -votes, -pop)

        return min(results, key=_score)

    def _score_no_year(item: Dict[str, Any]) -> tuple:
        votes = _safe_int(item.get("vote_count"))
        pop = _safe_float(item.get("popularity"))
        return (-votes, -pop)

    return sorted(results, key=_score_no_year)[0]


def _to_tmdb_meta(raw: Dict[str, Any], media_type: str) -> TmdbMeta:  # noqa: C901  # modularity: ignore
    title = raw.get("title") or raw.get("name")
    original_title = raw.get("original_title") or raw.get("original_name")
    overview = raw.get("overview")
    date_str = raw.get("release_date") or raw.get("first_air_date")
    year = None
    if date_str:
        try:
            year = int(str(date_str)[:4])
        except (ValueError, TypeError):
            # 个别条目可能只有年份或非法日期，忽略解析错误
            year = None
    release_dt = None
    if date_str:
        try:
            release_dt = datetime.strptime(str(date_str), "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            # 个别条目可能只有年份或非法日期，忽略解析错误
            release_dt = None

    poster_path = raw.get("poster_path")
    backdrop_path = raw.get("backdrop_path")

    # PR2: Fallback backdrop from images.backdrops when detail.backdrop_path is missing.
    if not backdrop_path:
        try:
            s = get_settings()
            enabled = _settings_bool(getattr(s, "TMDB_BACKDROP_FROM_IMAGES_ENABLED", True), default=True)
        except Exception as e:
            biz.warn_once("⚠️ TMDB 配置读取失败：无法读取 TMDB_BACKDROP_FROM_IMAGES_ENABLED，将默认开启 images 兜底。建议：如需排查请查看 traceback。", exc=e)
            enabled = True
        if enabled:
            images = raw.get("images") or {}
            backdrops = images.get("backdrops") or []
            best_fp: Optional[str] = None
            best_score: tuple[int, float, int] = (-1, -1.0, -1)
            for bd in backdrops:
                if not isinstance(bd, dict):
                    continue
                fp = bd.get("file_path")
                if not fp or not isinstance(fp, str):
                    continue
                try:
                    vote_count = int(bd.get("vote_count") or 0)
                except Exception:
                    vote_count = 0
                try:
                    vote_avg = float(bd.get("vote_average") or 0.0)
                except Exception:
                    vote_avg = 0.0
                try:
                    width = int(bd.get("width") or 0)
                except Exception:
                    width = 0
                score = (vote_count, vote_avg, width)
                if score > best_score:
                    best_score = score
                    best_fp = fp
            if best_fp:
                backdrop_path = best_fp
                biz.detail(
                    "ℹ️ TMDB Backdrop 兜底命中：detail.backdrop_path 为空，已从 images.backdrops 选择候选并继续。",
                    选择来源="images.backdrops",
                    file_path=best_fp,
                    score=str(best_score),
                )
    poster_url = get_tmdb_image_url(poster_path) if poster_path else None
    backdrop_url = get_tmdb_image_url(backdrop_path) if backdrop_path else None

    genres = [g.get("name") for g in raw.get("genres") or [] if g.get("name")]
    spoken_languages = [lang.get("iso_639_1") for lang in raw.get("spoken_languages") or [] if lang.get("iso_639_1")]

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
