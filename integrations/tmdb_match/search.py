from __future__ import annotations

import hashlib
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, Optional

import httpx

from core.cache import TTLCache
from core.exceptions import build_degraded_context
from core.log_helper import log_helper
from core.logging import get_biz_logger

from .client import candidate_from_mapping, db_cache_key, db_get_json, db_set_json, http_get_json_with_retry
from .runtime_config import get_tmdb_match_runtime
from .search_result import SearchCandidates, TmdbSearchError, is_valid_search_response
from .tmdb_match_core import Candidate, get_http_client, get_settings

# 年份兜底：从标题里提取 (2026) / （2026） / [2026] 等
_YEAR_IN_TITLE_RE = re.compile(r"[\(\[（【]\s*(\d{4})\s*[\)\]）】]")


biz = get_biz_logger(__name__)

SearchCacheKey = tuple[Any, ...]

_SEARCH_CACHE: TTLCache[SearchCacheKey, object] = TTLCache(maxsize=2048, default_ttl=900)
_SEARCH_CACHE_VERSION = "search:v2"


@dataclass
class _SearchProgress:
    successful_pages: int = 0
    errors: list[TmdbSearchError] = field(default_factory=list)


def _api_key_fingerprint(api_key: str) -> str:
    """Short hash of the API key for cache keys: a new key never reuses results (esp. empty ones) cached under the old key."""

    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class _SearchRuntimeOptions:
    limit: int
    fetch_n: int
    max_pages: int
    primary_lang: str
    enable_dual: bool
    langs: list[str]
    ttl_s: int
    neg_ttl_s: int


@dataclass(frozen=True)
class _SearchPageRequest:
    language: str
    page: int
    params: dict[str, Any]


_VIDEO_SEARCH_EXTS = {
    "mp4",
    "mkv",
    "avi",
    "mov",
    "wmv",
    "flv",
    "ts",
    "m2ts",
    "mpg",
    "mpeg",
}


def _owner_reason(site: str, reason: str) -> str:
    owner = site.removeprefix("tmdb_match.search.")
    return f"{owner}:{reason}"


@log_helper
def _warn_tmdb_search(
    message: str,
    *,
    site: str,
    reason: str,
    exc: BaseException | None = None,
    exc_info: Any = False,
    **kwargs: Any,
) -> None:
    if exc is not None and exc_info is False:
        exc_info = True
    owner_reason = _owner_reason(site, reason)
    biz.warn_once(
        message,
        key=f"tmdb_match.search:{owner_reason}",
        site=site,
        reason=owner_reason,
        degraded=asdict(
            build_degraded_context(
                source=site,
                reason=owner_reason,
                recovered_by="tmdb_match.search.warn_once",
                impact_scope="tmdb_match_search",
            )
        ),
        exc_info=exc_info,
        **kwargs,
    )


def _dedupe_preserving_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


def _should_pass_year_hint(title: str, year: Optional[int]) -> bool:
    if year is None:
        return False
    try:
        y = int(year)
    except (ValueError, TypeError) as e:
        message = (
            "⚠️ TMDB 搜索年份提示解析失败：已忽略无效年份提示，搜索将继续。"
            "建议：检查传入 year 类型。"
            f"year={year}，类型={type(year).__name__}，原因={type(e).__name__}"
        )
        _warn_tmdb_search(
            message,
            site="tmdb_match.search._should_pass_year_hint.parse_year",
            reason="year_hint_parse_failed",
            exc=e,
        )
        return False
    if y < 1870 or y > 2100:
        return False
    t = (title or "").strip()
    if len(t) < 4:
        return False
    toks = re.split(r"\s+", t)
    if len(toks) == 1 and len(toks[0]) <= 6:
        return False
    low = t.lower().strip(". ")
    if low in _VIDEO_SEARCH_EXTS:
        return False
    return True


def _build_typed_search_params(
    *,
    api_key: str,
    title: str,
    language: str,
    page: int,
    pass_year: bool,
    year: Optional[int],
    kind: str,
) -> Dict[str, Any]:
    params: Dict[str, Any] = {
        "api_key": api_key,
        "query": title,
        "language": language,
        "page": page,
    }
    if pass_year and year is not None:
        if kind == "movie":
            params["year"] = int(year)
        else:
            params["first_air_date_year"] = int(year)
    return params


def _build_multi_search_params(
    *,
    api_key: str,
    title: str,
    language: str,
    page: int,
) -> Dict[str, Any]:
    return {
        "api_key": api_key,
        "query": title,
        "language": language,
        "page": page,
    }


def _apply_max_candidates(limit: int, max_candidates: Optional[int], *, site: str) -> int:
    if max_candidates is None:
        return limit
    try:
        return int(max_candidates)
    except (ValueError, TypeError) as e:
        _warn_tmdb_search(
            "⚠️ TMDB 搜索候选数解析失败：已忽略 max_candidates 覆盖值，继续使用默认 limit。"
            f"建议：检查 max_candidates 类型。max_candidates={max_candidates}，类型={type(max_candidates).__name__}，原因={type(e).__name__}",
            site=f"{site}.parse_max_candidates",
            reason="max_candidates_parse_failed",
            exc=e,
        )
        return limit


def _read_fetch_n(settings: Any, limit: int) -> int:
    try:
        fetch_n = int(getattr(settings, "TMDB_SEARCH_FETCH_N", 40))
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(f"TMDB_SEARCH_FETCH_N 配置读取失败（使用默认值 40） - 原因={type(e).__name__}")
        fetch_n = 40
    return max(fetch_n, int(limit), 20)


def _apply_max_pages_override(max_pages: int, max_pages_override: Optional[int]) -> int:
    if max_pages_override is None:
        return max_pages
    try:
        override = int(max_pages_override)
    except (ValueError, TypeError) as e:
        msg = (
            "max_pages_override 转换失败（已忽略） - "
            f"max_pages_override={max_pages_override}, "
            f"类型={type(max_pages_override).__name__}, 原因={type(e).__name__}"
        )
        biz.detail(msg)
        return max_pages
    return min(max_pages, override) if override > 0 else max_pages


def _read_max_pages(settings: Any, fetch_n: int, max_pages_override: Optional[int], *, site: str) -> int:
    max_pages = max(1, (fetch_n + 19) // 20)
    if max_pages_override is not None:
        return _apply_max_pages_override(max_pages, max_pages_override)
    try:
        max_pages_cfg = int(getattr(settings, "TMDB_SEARCH_MAX_PAGES", max_pages))
        return min(max_pages, max_pages_cfg) if max_pages_cfg > 0 else max_pages
    except (ValueError, TypeError, AttributeError) as e:
        _warn_tmdb_search(
            f"⚠️ TMDB 搜索页数配置读取失败：已忽略 TMDB_SEARCH_MAX_PAGES 覆盖值，继续使用计算页数。建议：检查配置值类型。原因={type(e).__name__}",
            site=f"{site}.read_max_pages_config",
            reason="max_pages_config_parse_failed",
            exc=e,
        )
        return max_pages


def _read_search_languages(settings: Any) -> tuple[str, bool, list[str]]:
    primary_lang = str(getattr(settings, "TMDB_LANGUAGE", "zh-CN") or "zh-CN").strip() or "zh-CN"
    enable_dual = bool(getattr(settings, "TMDB_ENABLE_DUAL_LANGUAGE_SEARCH", True))
    langs: list[str] = [primary_lang]
    if not enable_dual:
        return primary_lang, enable_dual, langs
    if primary_lang.lower() != "en-us":
        langs.append("en-US")
    if primary_lang.lower() != "zh-cn":
        langs.append("zh-CN")
    return primary_lang, enable_dual, _dedupe_preserving_order(langs)


def _read_search_cache_ttls(settings: Any) -> tuple[int, int]:
    try:
        raw_ttl = getattr(settings, "TMDB_SEARCH_CACHE_TTL", None)
        ttl_s = int((raw_ttl if raw_ttl is not None else getattr(settings, "TMDB_CACHE_TTL", 900)) or 900)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(f"TMDB_SEARCH_CACHE_TTL 配置读取失败（使用默认值 900） - 原因={type(e).__name__}")
        ttl_s = 900
    try:
        neg_ttl_s = int(getattr(settings, "TMDB_NEGATIVE_CACHE_TTL", 180) or 180)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(f"TMDB_NEGATIVE_CACHE_TTL 配置读取失败（使用默认值 180） - 原因={type(e).__name__}")
        neg_ttl_s = 180
    return ttl_s, max(30, min(int(ttl_s or 900), int(neg_ttl_s or 180)))


def _build_search_runtime_options(
    settings: Any,
    *,
    limit: int,
    max_candidates: Optional[int],
    max_pages_override: Optional[int],
    site: str,
) -> _SearchRuntimeOptions:
    limit = _apply_max_candidates(limit, max_candidates, site=site)
    fetch_n = _read_fetch_n(settings, limit)
    max_pages = _read_max_pages(settings, fetch_n, max_pages_override, site=site)
    primary_lang, enable_dual, langs = _read_search_languages(settings)
    ttl_s, neg_ttl_s = _read_search_cache_ttls(settings)
    biz.detail("· 详细：已生成查询变体并将按语言轮询", 语言=",".join(langs))
    return _SearchRuntimeOptions(limit, fetch_n, max_pages, primary_lang, enable_dual, langs, ttl_s, neg_ttl_s)


async def _read_cached_candidates(
    *,
    cache_key: SearchCacheKey,
    db_key: str,
    ttl_s: int,
    neg_ttl_s: int,
    site: str,
) -> SearchCandidates | None:
    cached = _SEARCH_CACHE.get(cache_key)
    if isinstance(cached, list):
        return SearchCandidates(cached)
    try:
        cached_db = await db_get_json(db_key)
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        _warn_tmdb_search(
            f"⚠️ TMDB 搜索数据库缓存读取失败：已忽略 DB cache miss/failure，继续请求远端。建议：检查缓存存储状态。db_key={db_key}，原因={type(e).__name__}",
            site=f"{site}.read_db_cache",
            reason="db_cache_read_failed",
            exc=e,
        )
        return None
    if not isinstance(cached_db, list):
        return None
    out_db = [candidate for item in cached_db if (candidate := candidate_from_mapping(item)) is not None]
    if out_db or cached_db == []:
        _SEARCH_CACHE.set(cache_key, list(out_db), ttl=(ttl_s if out_db else neg_ttl_s))
        return SearchCandidates(out_db)
    return None


def _extract_candidate_id(item: dict[str, Any]) -> int:
    try:
        return int(item.get("id") or 0)
    except (ValueError, TypeError) as e:
        biz.detail(f"TMDB ID 转换失败（已跳过） - id={item.get('id')}, 类型={type(item.get('id')).__name__}, 原因={type(e).__name__}")
        return 0


def _extract_candidate_year(item: dict[str, Any], title: str, *, site: str) -> int | None:
    date_text = str(item.get("release_date") or item.get("first_air_date") or "").strip()
    if len(date_text) >= 4 and date_text[:4].isdigit():
        try:
            return int(date_text[:4])
        except (ValueError, TypeError) as e:
            _warn_tmdb_search(
                f"⚠️ TMDB 搜索结果年份提取失败：已忽略该候选年份字段，候选仍可参与排序。建议：检查 TMDB date 字段。date0={date_text}，原因={type(e).__name__}",
                site=f"{site}.extract_result_year",
                reason="result_year_extract_failed",
                exc=e,
            )
    return _extract_candidate_year_from_title(item, title, site=site)


def _extract_candidate_year_from_title(item: dict[str, Any], title: str, *, site: str) -> int | None:
    try:
        match = _YEAR_IN_TITLE_RE.search(title)
        if not match:
            match = _YEAR_IN_TITLE_RE.search(str(item.get("original_title") or item.get("original_name") or ""))
        return int(match.group(1)) if match else None
    except (ValueError, TypeError, AttributeError) as e:
        _warn_tmdb_search(
            f"⚠️ TMDB 搜索标题年份提取失败：已忽略标题内年份兜底，候选仍可参与排序。建议：检查标题字段。title0={title}，原因={type(e).__name__}",
            site=f"{site}.extract_title_year",
            reason="result_title_year_extract_failed",
            exc=e,
        )
        return None


def _optional_float(value: Any, *, label: str) -> float | None:
    try:
        return float(value) if value is not None else None
    except (ValueError, TypeError) as e:
        biz.detail(f"{label}转换失败（已忽略） - value={value}, 类型={type(value).__name__}, 原因={type(e).__name__}")
        return None


def _optional_int(value: Any, *, label: str) -> int | None:
    try:
        return int(value) if value is not None else None
    except (ValueError, TypeError) as e:
        biz.detail(f"{label}转换失败（已忽略） - value={value}, 类型={type(value).__name__}, 原因={type(e).__name__}")
        return None


def _candidate_from_search_item(
    item: dict[str, Any],
    *,
    media_type: str,
    site: str,
) -> Candidate | None:
    tmdb_id = _extract_candidate_id(item)
    if tmdb_id <= 0:
        return None
    title = str(item.get("title") or item.get("name") or "").strip()
    if not title:
        return None
    return Candidate(
        tmdb_id=tmdb_id,
        media_type=media_type,
        title=title,
        year=_extract_candidate_year(item, title, site=site),
        rating=_optional_float(item.get("vote_average"), label="评分"),
        vote_count=_optional_int(item.get("vote_count"), label="投票数"),
        score=1.0,
        extra=item,
    )


def _passes_multi_year_filter(candidate: Candidate, year: Optional[int]) -> bool:
    if year is None or candidate.year is None:
        return True
    try:
        return abs(int(candidate.year) - int(year)) <= 1
    except (ValueError, TypeError):
        return True


async def _fetch_search_page(
    *,
    client: Any,
    url: str,
    runtime: Any,
    request: _SearchPageRequest,
) -> list[dict[str, Any]]:
    try:
        status, data, _ = await http_get_json_with_retry(
            client,
            url,
            params=request.params,
            timeout=runtime.timeout_s,
            max_attempts=runtime.retry_max_attempts,
            backoff=runtime.retry_backoff,
            log_ctx="tmdb_search",
        )
    except (httpx.HTTPError, OSError) as exc:
        raise TmdbSearchError("network_error") from exc
    if status != 200:
        reason = {0: "network_error", 401: "authentication_failed", 403: "authentication_failed", 429: "rate_limited"}.get(status)
        raise TmdbSearchError(reason or ("service_unavailable" if status >= 500 else "http_error"), status=status or None)
    if not is_valid_search_response(status, data):
        raise TmdbSearchError("invalid_response", status=status)
    return [item for item in data["results"] if isinstance(item, dict)]


def _append_candidate(
    *,
    out: list[Candidate],
    candidate: Candidate | None,
    seen_keys: set[tuple[int, str]],
    fetch_n: int,
) -> bool:
    if candidate is None:
        return False
    key = (int(candidate.tmdb_id), str(candidate.media_type or ""))
    if key in seen_keys:
        return False
    seen_keys.add(key)
    out.append(candidate)
    return len(out) >= fetch_n


async def _collect_search_candidates(
    *,
    requests: Callable[[str, int], _SearchPageRequest | None],
    convert_item: Callable[[dict[str, Any]], Candidate | None],
    client: Any,
    url: str,
    runtime: Any,
    options: _SearchRuntimeOptions,
    detail_type: str,
) -> tuple[SearchCandidates, int, float]:
    out: list[Candidate] = []
    progress = _SearchProgress()
    seen_keys: set[tuple[int, str]] = set()
    t0 = time.perf_counter()
    req_i = 0
    for language in options.langs:
        stop = await _collect_language_candidates(
            language=language,
            requests=requests,
            convert_item=convert_item,
            client=client,
            url=url,
            runtime=runtime,
            options=options,
            detail_type=detail_type,
            out=out,
            seen_keys=seen_keys,
            progress=progress,
        )
        req_i += stop
        if len(out) >= options.fetch_n:
            break
    if not progress.successful_pages:
        raise progress.errors[0] if progress.errors else TmdbSearchError("no_requests")
    return SearchCandidates(out, complete=not progress.errors, errors=tuple(str(error) for error in progress.errors)), req_i, t0


async def _collect_language_candidates(
    *,
    language: str,
    requests: Callable[[str, int], _SearchPageRequest | None],
    convert_item: Callable[[dict[str, Any]], Candidate | None],
    client: Any,
    url: str,
    runtime: Any,
    options: _SearchRuntimeOptions,
    detail_type: str,
    out: list[Candidate],
    seen_keys: set[tuple[int, str]],
    progress: _SearchProgress,
) -> int:
    req_delta = 0
    for page in range(1, options.max_pages + 1):
        request = requests(language, page)
        if request is None:
            progress.errors.append(TmdbSearchError("invalid_parameters"))
            continue
        req_delta += 1
        biz.detail("· 详细：发送搜索请求", 类型=detail_type, 语言=language, 页=page)
        try:
            items = await _fetch_search_page(client=client, url=url, runtime=runtime, request=request)
        except TmdbSearchError as exc:
            progress.errors.append(exc)
            continue
        progress.successful_pages += 1
        if not items:
            break
        if _append_search_page_candidates(out, items, convert_item, seen_keys, options.fetch_n):
            break
    return req_delta


def _append_search_page_candidates(
    out: list[Candidate],
    items: list[dict[str, Any]],
    convert_item: Callable[[dict[str, Any]], Candidate | None],
    seen_keys: set[tuple[int, str]],
    fetch_n: int,
) -> bool:
    for item in items:
        if _append_candidate(out=out, candidate=convert_item(item), seen_keys=seen_keys, fetch_n=fetch_n):
            return True
    return False


def _emit_search_detail(
    *,
    site: str,
    media_type: str,
    title: str,
    year: Optional[int],
    options: _SearchRuntimeOptions,
    req_i: int,
    candidates: int,
    t0: float,
) -> None:
    try:
        biz.detail(
            "· 详细：TMDB 搜索完成",
            media_type=media_type,
            query=(title[:80] + ("…" if len(title) > 80 else "")),
            year=year,
            langs=len(options.langs),
            req=req_i,
            max_pages=options.max_pages,
            candidates=candidates,
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )
    except Exception:
        _warn_tmdb_search(
            "⚠️ TMDB 搜索详细日志输出失败：已忽略 detail 日志失败，搜索结果不受影响。建议：检查日志字段序列化。",
            site=f"{site}.emit_detail_log",
            reason="detail_log_failed",
            exc_info=True,
        )


def _cache_payload(candidates: list[Candidate], *, fallback_media_type: str) -> list[dict[str, Any]]:
    return [
        {
            "tmdb_id": int(candidate.tmdb_id),
            "media_type": str(candidate.media_type or fallback_media_type),
            "title": str(candidate.title or ""),
            "year": int(candidate.year) if isinstance(candidate.year, int) else None,
            "rating": float(candidate.rating) if candidate.rating is not None else None,
            "vote_count": int(candidate.vote_count) if candidate.vote_count is not None else None,
            "score": float(candidate.score) if candidate.score is not None else None,
        }
        for candidate in candidates
    ]


async def _write_search_caches(
    *,
    cache_key: SearchCacheKey,
    db_key: str,
    candidates: SearchCandidates,
    ttl_write: int,
    fallback_media_type: str,
    site: str,
) -> None:
    if not candidates.complete:
        return
    try:
        _SEARCH_CACHE.set(cache_key, list(candidates), ttl=ttl_write)
    except (ValueError, TypeError) as e:
        _warn_tmdb_search(
            "⚠️ TMDB 搜索内存缓存写入失败：已忽略 in-memory cache 写入失败，结果仍会返回。"
            f"建议：检查缓存 key/ttl。cache_key={cache_key}，ttl={ttl_write}，原因={type(e).__name__}",
            site=f"{site}.write_memory_cache",
            reason="memory_cache_write_failed",
            exc=e,
        )
    try:
        await db_set_json(db_key, _cache_payload(candidates, fallback_media_type=fallback_media_type), ttl=ttl_write)
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        _warn_tmdb_search(
            "⚠️ TMDB 搜索数据库缓存写入失败：已忽略 DB cache 写入失败，结果仍会返回。"
            f"建议：检查缓存存储状态。db_key={db_key}，ttl={ttl_write}，原因={type(e).__name__}",
            site=f"{site}.write_db_cache",
            reason="db_cache_write_failed",
            exc=e,
        )


def _normalize_search_year(year: Optional[int]) -> int | None:
    try:
        return int(year) if year is not None else None
    except (TypeError, ValueError, OverflowError) as exc:
        raise TmdbSearchError("invalid_parameters") from exc


async def search_candidates_via_tmdb(
    title: str,
    media_type: Optional[str] = None,
    *,
    year: Optional[int] = None,
    limit: int = 8,
    max_candidates: Optional[int] = None,
    max_pages_override: Optional[int] = None,
    tv_hint: Optional[bool] = None,
) -> SearchCandidates:
    mt: Optional[str] = None
    if media_type is not None:
        mt = str(media_type).strip().lower() or None
    elif tv_hint is not None:
        mt = "tv" if bool(tv_hint) else "movie"

    if mt:
        mt = "movie" if mt == "movie" else "tv"
        if mt == "movie":
            return await search_candidates_movie_via_tmdb(title, year=year, limit=limit, max_candidates=max_candidates, max_pages_override=max_pages_override)
        return await search_candidates_tv_via_tmdb(title, year=year, limit=limit, max_candidates=max_candidates, max_pages_override=max_pages_override)

    return await search_candidates_multi_via_tmdb(title, year=year, limit=limit, max_candidates=max_candidates, max_pages_override=max_pages_override)


async def _search_candidates_typed_via_tmdb(
    title: str,
    *,
    endpoint: str,
    kind: str,
    year: Optional[int] = None,
    limit: int = 8,
    max_candidates: Optional[int] = None,
    max_pages_override: Optional[int] = None,
) -> SearchCandidates:
    site = "tmdb_match.search._search_candidates_typed_via_tmdb"
    settings = get_settings()
    api_key = str(getattr(settings, "TMDB_API_KEY", "") or "").strip()
    if not api_key:
        raise TmdbSearchError("missing_api_key")

    options = _build_search_runtime_options(
        settings,
        limit=limit,
        max_candidates=max_candidates,
        max_pages_override=max_pages_override,
        site=site,
    )
    norm_title = (title or "").strip().lower()
    year_norm = _normalize_search_year(year)
    cache_key = (
        _SEARCH_CACHE_VERSION,
        kind,
        norm_title,
        year_norm,
        int(options.limit),
        options.primary_lang.lower(),
        bool(options.enable_dual),
        int(options.max_pages),
        _api_key_fingerprint(api_key),
    )
    db_key = db_cache_key(*cache_key)
    cached = await _read_cached_candidates(cache_key=cache_key, db_key=db_key, ttl_s=options.ttl_s, neg_ttl_s=options.neg_ttl_s, site=site)
    if cached is not None:
        return cached

    runtime = get_tmdb_match_runtime()
    url = runtime.build_api_url(f"/search/{endpoint}")
    pass_year = _should_pass_year_hint(title, year)
    client = await get_http_client()

    def build_request(language: str, page: int) -> _SearchPageRequest | None:
        try:
            params = _build_typed_search_params(
                api_key=api_key,
                title=title,
                language=language,
                page=page,
                pass_year=pass_year,
                year=year,
                kind=kind,
            )
            return _SearchPageRequest(language=language, page=page, params=params)
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            _warn_tmdb_search(
                "⚠️ TMDB typed 搜索参数构建失败：已跳过本次请求，搜索流程继续。建议：检查 title/year/language/page 输入。",
                site=f"{site}.build_params",
                reason="build_params_failed",
                exc=e,
                language=language,
                page=page,
            )
            return None

    out, req_i, t0 = await _collect_search_candidates(
        requests=build_request,
        convert_item=lambda item: _candidate_from_search_item(item, media_type=kind, site=site),
        client=client,
        url=url,
        runtime=runtime,
        options=options,
        detail_type=kind,
    )
    _emit_search_detail(site=site, media_type=kind, title=title, year=year, options=options, req_i=req_i, candidates=len(out), t0=t0)
    ttl_write = options.ttl_s if out else options.neg_ttl_s
    await _write_search_caches(cache_key=cache_key, db_key=db_key, candidates=out, ttl_write=ttl_write, fallback_media_type=kind, site=site)
    return out


async def search_candidates_movie_via_tmdb(
    title: str,
    *,
    year: Optional[int] = None,
    limit: int = 8,
    max_candidates: Optional[int] = None,
    max_pages_override: Optional[int] = None,
) -> SearchCandidates:
    return await _search_candidates_typed_via_tmdb(
        title,
        endpoint="movie",
        kind="movie",
        year=year,
        limit=limit,
        max_candidates=max_candidates,
        max_pages_override=max_pages_override,
    )


async def search_candidates_tv_via_tmdb(
    title: str,
    *,
    year: Optional[int] = None,
    limit: int = 8,
    max_candidates: Optional[int] = None,
    max_pages_override: Optional[int] = None,
) -> SearchCandidates:
    return await _search_candidates_typed_via_tmdb(
        title,
        endpoint="tv",
        kind="tv",
        year=year,
        limit=limit,
        max_candidates=max_candidates,
        max_pages_override=max_pages_override,
    )


async def search_candidates_multi_via_tmdb(
    title: str,
    *,
    year: Optional[int] = None,
    limit: int = 8,
    max_candidates: Optional[int] = None,
    max_pages_override: Optional[int] = None,
) -> SearchCandidates:
    site = "tmdb_match.search.search_candidates_multi_via_tmdb"
    settings = get_settings()
    api_key = str(getattr(settings, "TMDB_API_KEY", "") or "").strip()
    if not api_key:
        raise TmdbSearchError("missing_api_key")

    runtime = get_tmdb_match_runtime()
    options = _build_search_runtime_options(
        settings,
        limit=limit,
        max_candidates=max_candidates,
        max_pages_override=max_pages_override,
        site=site,
    )
    cache_key = (
        _SEARCH_CACHE_VERSION,
        "search_multi",
        (title or "").strip().lower(),
        _normalize_search_year(year),
        int(options.limit),
        options.primary_lang.lower(),
        bool(options.enable_dual),
        int(options.max_pages),
        _api_key_fingerprint(api_key),
    )
    db_key = db_cache_key(*cache_key)
    cached = await _read_cached_candidates(cache_key=cache_key, db_key=db_key, ttl_s=options.ttl_s, neg_ttl_s=options.neg_ttl_s, site=site)
    if cached is not None:
        return cached

    url = runtime.build_api_url("/search/multi")
    client = await get_http_client()

    def build_request(language: str, page: int) -> _SearchPageRequest | None:
        try:
            return _SearchPageRequest(
                language=language,
                page=page,
                params=_build_multi_search_params(api_key=api_key, title=title, language=language, page=page),
            )
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            _warn_tmdb_search(
                "⚠️ TMDB multi 搜索参数构建失败：已跳过本次请求，搜索流程继续。建议：检查 title/language/page 输入。",
                site=f"{site}.build_params",
                reason="build_params_failed",
                exc=e,
                language=language,
                page=page,
            )
            return None

    def convert_item(item: dict[str, Any]) -> Candidate | None:
        media_type = str(item.get("media_type") or "").strip().lower()
        if media_type not in ("movie", "tv"):
            return None
        candidate = _candidate_from_search_item(item, media_type=media_type, site=site)
        return candidate if candidate is not None and _passes_multi_year_filter(candidate, year) else None

    out, req_i, t0 = await _collect_search_candidates(
        requests=build_request,
        convert_item=convert_item,
        client=client,
        url=url,
        runtime=runtime,
        options=options,
        detail_type="multi",
    )
    _emit_search_detail(site=site, media_type="multi", title=title, year=year, options=options, req_i=req_i, candidates=len(out), t0=t0)
    ttl_write = options.ttl_s if out else options.neg_ttl_s
    await _write_search_caches(cache_key=cache_key, db_key=db_key, candidates=out, ttl_write=ttl_write, fallback_media_type="", site=site)
    return out
