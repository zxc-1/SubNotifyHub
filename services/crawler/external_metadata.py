from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from services.crawler.external_metadata_config import (
    DEFAULT_EXTERNAL_METADATA_PROVIDER,
    DEFAULT_EXTERNAL_METADATA_TTL_SECONDS,
    ExternalMetadataConfig,
)
from services.crawler.external_metadata_registry import (
    DISABLED_EXTERNAL_META_PROVIDER,
    UNSUPPORTED_EXTERNAL_META_PROVIDER,
    ExternalMetadataProviderError,
    ProviderChainContext,
    chain_for_context,
    ensure_provider_allowed,
    get_external_metadata_fetcher,
    normalize_provider_name,
)
from services.crawler.external_metadata_safety import (
    is_image_path_url,
    sanitize_external_meta_error,
    sanitize_external_metadata_object,
)

DEFAULT_PROVIDER = DEFAULT_EXTERNAL_METADATA_PROVIDER
DEFAULT_TTL_SECONDS = DEFAULT_EXTERNAL_METADATA_TTL_SECONDS

ProviderFetcher = Callable[[str, str], Awaitable["ExternalMetadata | dict[str, Any]"]]


@dataclass(slots=True)
class ExternalMetadata:
    number: str
    provider: str = DEFAULT_PROVIDER
    provider_url: str = ""
    title: str = ""
    release_date: str = ""
    runtime: str = ""
    director: str = ""
    studio: str = ""
    label: str = ""
    series: str = ""
    actors: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    cover_url: str = ""
    preview_urls: list[str] = field(default_factory=list)
    summary: str = ""
    rating: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    sample_video_url: str = ""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_dt(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        try:
            dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _json_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    try:
        decoded = json.loads(str(value or "[]"))
    except (TypeError, ValueError):
        decoded = []
    if not isinstance(decoded, list):
        return []
    return [str(item) for item in decoded if str(item).strip()]


def _json_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    try:
        decoded = json.loads(str(value or "{}"))
    except (TypeError, ValueError):
        decoded = {}
    return dict(decoded) if isinstance(decoded, dict) else {}


def _cached_preview_urls(row: Mapping[str, Any]) -> list[str]:
    """缓存行里的第三方预览图；详情页展示和 /preview 白名单共用这一份。

    旧版 javdb 解析把「相关影片」的 /v/xxx 和 /login 也当成了预览图，这些行没重抓前一直留在库里，读取时按现行规则再筛一遍。
    """
    urls = _json_list(row.get("preview_urls_json"))
    if str(row.get("provider") or "").strip().lower() == "javdb":
        return [url for url in urls if is_image_path_url(url)]
    return urls


def _message(exc: BaseException) -> str:
    return sanitize_external_meta_error(exc)


def _normalize_number(number: Any) -> str:
    return str(number or "").strip().upper()


def _number_aliases(number: Any) -> tuple[str, ...]:
    normalized = _normalize_number(number)
    if not normalized:
        return ()
    out: list[str] = []
    for part in re.split(r"[,，、/|;；]+", normalized):
        alias = part.strip()
        if alias and alias not in out:
            out.append(alias)
    return tuple(out) or (normalized,)


def _normalize_provider(provider: Any) -> str:
    return str(provider or DEFAULT_PROVIDER).strip().lower() or DEFAULT_PROVIDER


def _coerce_metadata(value: ExternalMetadata | dict[str, Any], *, number: str, provider: str) -> ExternalMetadata:
    if isinstance(value, ExternalMetadata):
        value.number = _normalize_number(value.number or number)
        value.provider = _normalize_provider(value.provider or provider)
        return sanitize_external_metadata_object(value)
    raw = dict(value or {})
    return sanitize_external_metadata_object(
        ExternalMetadata(
            number=_normalize_number(raw.get("number") or number),
            provider=_normalize_provider(raw.get("provider") or provider),
            provider_url=str(raw.get("provider_url") or raw.get("providerUrl") or ""),
            title=str(raw.get("title") or ""),
            release_date=str(raw.get("release_date") or raw.get("releaseDate") or ""),
            runtime=str(raw.get("runtime") or ""),
            director=str(raw.get("director") or ""),
            studio=str(raw.get("studio") or ""),
            label=str(raw.get("label") or ""),
            series=str(raw.get("series") or ""),
            actors=list(raw.get("actors") or []),
            tags=list(raw.get("tags") or []),
            cover_url=str(raw.get("cover_url") or raw.get("coverUrl") or ""),
            preview_urls=list(raw.get("preview_urls") or raw.get("previewUrls") or []),
            summary=str(raw.get("summary") or ""),
            rating=raw.get("rating"),
            raw=_json_dict(raw.get("raw") or {}),
            sample_video_url=str(raw.get("sample_video_url") or raw.get("sampleVideoUrl") or ""),
        )
    )


def _empty_meta(*, status: str, provider: str, error_message: str = "") -> dict[str, Any]:
    return {
        "status": status,
        "provider": provider,
        "title": "",
        "releaseDate": "",
        "runtime": "",
        "director": "",
        "studio": "",
        "label": "",
        "series": "",
        "actors": [],
        "tags": [],
        "coverUrl": "",
        "summary": "",
        "rating": None,
        "previewUrls": [],
        "providerUrl": "",
        "fetchedAt": "",
        "expiresAt": "",
        "errorMessage": error_message,
        "lastRefreshError": "",
    }


def _row_to_meta(row: dict[str, Any] | None, *, provider: str, now: datetime) -> dict[str, Any]:
    if not row:
        return _empty_meta(status="missing", provider=provider)

    row_status = str(row.get("status") or "failed").strip().lower()
    if row_status == "failed":
        out = _empty_meta(
            status="failed",
            provider=str(row.get("provider") or provider),
            error_message=sanitize_external_meta_error(str(row.get("error_message") or "")),
        )
        out["fetchedAt"] = _iso(_parse_dt(row.get("fetched_at")))
        out["expiresAt"] = _iso(_parse_dt(row.get("expires_at")))
        return out
    if row_status == "refreshing":
        return _empty_meta(status="refreshing", provider=str(row.get("provider") or provider))

    expires_at = _parse_dt(row.get("expires_at"))
    status = "fresh" if expires_at and expires_at > now else "stale"
    raw = _json_dict(row.get("raw_json"))
    out = {
        "status": status,
        "provider": str(row.get("provider") or provider),
        "title": str(row.get("title") or ""),
        "releaseDate": str(row.get("release_date") or ""),
        "studio": str(row.get("studio") or ""),
        "actors": _json_list(row.get("actors_json")),
        "tags": _json_list(row.get("tags_json")),
        "coverUrl": str(row.get("cover_url") or ""),
        "summary": str(row.get("summary") or ""),
        "rating": row.get("rating"),
        "previewUrls": _cached_preview_urls(row),
        "providerUrl": str(row.get("provider_url") or ""),
        "fetchedAt": _iso(_parse_dt(row.get("fetched_at"))),
        "expiresAt": _iso(expires_at),
        "errorMessage": "",
        "lastRefreshError": sanitize_external_meta_error(str(row.get("error_message") or "")) if row.get("error_message") else "",
    }
    sample_video_url = str(raw.get("sample_video_url") or raw.get("sampleVideoUrl") or "")
    if sample_video_url:
        out["sampleVideoUrl"] = sample_video_url
    for key in ("runtime", "director", "label", "series"):
        out[key] = str(raw.get(key) or "")
    if _is_provider_block_page_dict(out) or not _has_metadata_content_dict(out):
        return _empty_meta(status="missing", provider=str(out.get("provider") or provider))
    return out


async def _load_row(pool: Any, *, number: str, provider: str) -> dict[str, Any] | None:
    return await pool.fetchone_optional(
        """
        SELECT *
        FROM crawler.external_metadata_cache
        WHERE provider=$1 AND number=$2
        LIMIT 1
        """,
        provider,
        number,
    )


async def get_external_meta(
    pool: Any,
    number: str,
    provider: str = DEFAULT_PROVIDER,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    normalized = _normalize_number(number)
    provider0 = _normalize_provider(provider)
    if not normalized:
        return _empty_meta(status="missing", provider=provider0)
    row = await _load_row(pool, number=normalized, provider=provider0)
    return _row_to_meta(row, provider=provider0, now=now or _utc_now())


async def get_external_meta_for_chain(
    pool: Any,
    number: str,
    chain: Sequence[str],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    normalized = _normalize_number(number)
    now0 = now or _utc_now()
    providers = tuple(_normalize_provider(provider) for provider in chain if str(provider or "").strip())
    if not providers:
        providers = (DEFAULT_PROVIDER,)
    if not normalized:
        return _empty_meta(status="missing", provider=providers[0])

    aliases = _number_aliases(normalized)
    metas = [await get_external_meta(pool, alias, provider, now=now0) for provider in providers for alias in aliases]
    valid_metas = [meta for meta in metas if not _is_provider_block_page_dict(meta)]
    for meta in valid_metas:
        if meta.get("status") == "fresh":
            return meta
    for meta in valid_metas:
        if meta.get("status") == "stale":
            return meta
    failures = [meta for meta in valid_metas if meta.get("status") == "failed"]
    if failures:
        if len(failures) == len(valid_metas) and all(_is_lookup_miss_failure(meta) for meta in failures):
            return _missing_for_unresolved_chain(providers)
        return failures[0]
    return _empty_meta(status="missing", provider=providers[0])


async def _write_success(
    pool: Any,
    meta: ExternalMetadata,
    *,
    fetched_at: datetime,
    expires_at: datetime,
) -> None:
    meta = sanitize_external_metadata_object(meta)
    raw = dict(meta.raw or {})
    if meta.sample_video_url:
        raw["sample_video_url"] = meta.sample_video_url
    for key in ("runtime", "director", "label", "series"):
        value = str(getattr(meta, key, "") or "").strip()
        if value:
            raw[key] = value
    await pool.execute(
        """
        INSERT INTO crawler.external_metadata_cache (
          provider, number, provider_url, title, release_date, studio,
          actors_json, tags_json, cover_url, preview_urls_json, summary, rating,
          raw_json, status, error_message, last_failed_at, fetched_at, expires_at, updated_at
        )
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,'success',NULL,NULL,$14,$15,CURRENT_TIMESTAMP)
        ON CONFLICT(provider, number) DO UPDATE SET
          provider_url=excluded.provider_url,
          title=excluded.title,
          release_date=excluded.release_date,
          studio=excluded.studio,
          actors_json=excluded.actors_json,
          tags_json=excluded.tags_json,
          cover_url=excluded.cover_url,
          preview_urls_json=excluded.preview_urls_json,
          summary=excluded.summary,
          rating=excluded.rating,
          raw_json=excluded.raw_json,
          status='success',
          error_message=NULL,
          last_failed_at=NULL,
          fetched_at=excluded.fetched_at,
          expires_at=excluded.expires_at,
          updated_at=CURRENT_TIMESTAMP
        """,
        meta.provider,
        meta.number,
        meta.provider_url,
        meta.title,
        meta.release_date,
        meta.studio,
        json.dumps(meta.actors or [], ensure_ascii=False),
        json.dumps(meta.tags or [], ensure_ascii=False),
        meta.cover_url,
        json.dumps(meta.preview_urls or [], ensure_ascii=False),
        meta.summary,
        meta.rating,
        json.dumps(raw, ensure_ascii=False),
        _iso(fetched_at),
        _iso(expires_at),
    )


async def _write_failure(
    pool: Any,
    *,
    number: str,
    provider: str,
    error_message: str,
    failed_at: datetime,
    failure_cooldown_seconds: int = 12 * 3600,
) -> None:
    sanitized_error = sanitize_external_meta_error(error_message)
    expires_at = failed_at + timedelta(seconds=int(failure_cooldown_seconds or 12 * 3600))
    await pool.execute(
        """
        INSERT INTO crawler.external_metadata_cache (
          provider, number, actors_json, tags_json, preview_urls_json, raw_json,
          status, error_message, last_failed_at, fetched_at, expires_at, updated_at
        )
        VALUES ($1,$2,'[]','[]','[]','{}','failed',$3,$4,$4,$5,CURRENT_TIMESTAMP)
        ON CONFLICT(provider, number) DO UPDATE SET
          status=CASE
            WHEN crawler.external_metadata_cache.status='success' THEN crawler.external_metadata_cache.status
            ELSE 'failed'
          END,
          error_message=excluded.error_message,
          last_failed_at=excluded.last_failed_at,
          fetched_at=CASE
            WHEN crawler.external_metadata_cache.status='success' THEN crawler.external_metadata_cache.fetched_at
            ELSE excluded.fetched_at
          END,
          expires_at=CASE
            WHEN crawler.external_metadata_cache.status='success' THEN crawler.external_metadata_cache.expires_at
            ELSE excluded.expires_at
          END,
          updated_at=CURRENT_TIMESTAMP
        """,
        provider,
        number,
        sanitized_error,
        _iso(failed_at),
        _iso(expires_at),
    )


def _with_refresh_error(meta: dict[str, Any], error_message: str) -> dict[str, Any]:
    out = dict(meta or {})
    if out.get("status") in {"fresh", "stale"}:
        out["lastRefreshError"] = sanitize_external_meta_error(error_message)
    else:
        out["errorMessage"] = sanitize_external_meta_error(error_message)
    return out


def _has_metadata_content(meta: ExternalMetadata) -> bool:
    if _is_provider_block_page_meta(meta):
        return False
    return any(
        (
            meta.title,
            meta.cover_url,
            meta.preview_urls,
            meta.summary,
            meta.actors,
            meta.tags,
            meta.sample_video_url,
            meta.release_date,
            meta.runtime,
            meta.director,
            meta.studio,
            meta.label,
            meta.series,
            meta.rating is not None,
        )
    )


def _has_metadata_content_dict(meta: Mapping[str, Any]) -> bool:
    return any(
        (
            meta.get("title"),
            meta.get("coverUrl") or meta.get("cover_url"),
            meta.get("previewUrls") or meta.get("preview_urls"),
            meta.get("summary"),
            meta.get("actors"),
            meta.get("tags"),
            meta.get("sampleVideoUrl") or meta.get("sample_video_url"),
            meta.get("releaseDate") or meta.get("release_date"),
            meta.get("runtime"),
            meta.get("director"),
            meta.get("studio"),
            meta.get("label"),
            meta.get("series"),
            meta.get("rating") is not None,
        )
    )


def _is_provider_block_page_meta(meta: ExternalMetadata) -> bool:
    return _is_provider_block_page(
        provider=getattr(meta, "provider", ""),
        title=getattr(meta, "title", ""),
        provider_url=getattr(meta, "provider_url", ""),
    )


def _is_provider_block_page_dict(meta: Mapping[str, Any]) -> bool:
    return _is_provider_block_page(
        provider=meta.get("provider"),
        title=meta.get("title"),
        provider_url=meta.get("providerUrl") or meta.get("provider_url"),
    )


def _is_provider_block_page(*, provider: Any, title: Any, provider_url: Any) -> bool:
    provider = str(provider or "").strip().lower()
    title = str(title or "").strip().lower()
    provider_url = str(provider_url or "").strip().lower()
    if provider == "javbus" and ("driver-verify" in provider_url or "age verification javbus" in title):
        return True
    return False


def _config_or_default(config: ExternalMetadataConfig | None) -> ExternalMetadataConfig:
    if config is not None:
        return config
    return ExternalMetadataConfig()


async def _disabled_external_meta_response(pool: Any, *, number: str, provider: str, now: datetime) -> dict[str, Any]:
    cached = await get_external_meta(pool, number, provider, now=now)
    if cached.get("status") in {"fresh", "stale"}:
        return _with_refresh_error(cached, "external_meta_disabled")
    return _empty_meta(status="failed", provider=provider, error_message="external_meta_disabled")


def _failed_cache_in_cooldown(row: dict[str, Any] | None, *, now: datetime) -> bool:
    expires_at = _parse_dt((row or {}).get("expires_at"))
    return bool(expires_at and expires_at > now)


def _success_failure_in_cooldown(row: dict[str, Any] | None, *, now: datetime, cooldown_seconds: int) -> bool:
    last_failed_at = _parse_dt((row or {}).get("last_failed_at"))
    return bool(last_failed_at and last_failed_at + timedelta(seconds=cooldown_seconds) > now)


async def _cached_meta_if_refresh_not_needed(
    pool: Any,
    *,
    number: str,
    provider: str,
    now: datetime,
    config: ExternalMetadataConfig,
) -> dict[str, Any] | None:
    cached = await get_external_meta(pool, number, provider, now=now)
    if _is_provider_block_page_dict(cached):
        return None
    if cached.get("status") == "fresh":
        return cached
    row = await _load_row(pool, number=number, provider=provider)
    row_status = str((row or {}).get("status") or "").strip().lower()
    if row_status == "failed" and _failed_cache_in_cooldown(row, now=now):
        return _with_refresh_error(cached, "failure_cooldown")
    if row_status == "success" and _success_failure_in_cooldown(row, now=now, cooldown_seconds=config.failure_cooldown_seconds):
        return _with_refresh_error(cached, "failure_cooldown")
    return None


async def _rate_limited_external_meta_response(
    pool: Any,
    *,
    number: str,
    provider: str,
    now: datetime,
    config: ExternalMetadataConfig,
) -> dict[str, Any]:
    await _write_failure(
        pool,
        number=number,
        provider=provider,
        error_message="rate_limited",
        failed_at=now,
        failure_cooldown_seconds=config.failure_cooldown_seconds,
    )
    refreshed = await get_external_meta(pool, number, provider, now=now)
    return _with_refresh_error(refreshed, "rate_limited")


async def _write_provider_exception(
    pool: Any,
    *,
    number: str,
    provider: str,
    exc: BaseException,
    now: datetime,
    config: ExternalMetadataConfig,
) -> dict[str, Any]:
    await _write_failure(
        pool,
        number=number,
        provider=provider,
        error_message="not_found" if isinstance(exc, LookupError) else _message(exc),
        failed_at=now,
        failure_cooldown_seconds=config.failure_cooldown_seconds,
    )
    return await get_external_meta(pool, number, provider, now=now)


async def refresh_external_meta(
    pool: Any,
    number: str,
    provider_fetcher: ProviderFetcher,
    *,
    provider: str = DEFAULT_PROVIDER,
    force: bool = False,
    now: datetime | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    config: ExternalMetadataConfig | None = None,
    rate_limiter: Any | None = None,
) -> dict[str, Any]:
    now0 = now or _utc_now()
    normalized = _normalize_number(number)
    provider0 = _normalize_provider(provider)
    config0 = _config_or_default(config)
    success_ttl_seconds = config0.ttl_seconds if config is not None else int(ttl_seconds or DEFAULT_TTL_SECONDS)
    if not normalized:
        return _empty_meta(status="missing", provider=provider0)
    if not config0.enabled:
        return await _disabled_external_meta_response(pool, number=normalized, provider=provider0, now=now0)
    if not force:
        cached = await _cached_meta_if_refresh_not_needed(pool, number=normalized, provider=provider0, now=now0, config=config0)
        if cached is not None:
            return cached

    if rate_limiter is not None and not rate_limiter.check_and_record(
        provider0,
        window_seconds=config0.rate_limit_window_seconds,
        max_requests=config0.rate_limit_max_requests,
    ):
        return await _rate_limited_external_meta_response(pool, number=normalized, provider=provider0, now=now0, config=config0)

    try:
        fetched = await provider_fetcher(normalized, provider0)
        meta = _coerce_metadata(fetched, number=normalized, provider=provider0)
        meta.number = normalized
        if not _has_metadata_content(meta):
            raise LookupError("not_found")
        fetched_at = now0
        expires_at = fetched_at + timedelta(seconds=success_ttl_seconds)
        await _write_success(pool, meta, fetched_at=fetched_at, expires_at=expires_at)
        return await get_external_meta(pool, normalized, provider0, now=now0)
    except (RuntimeError, ValueError, TypeError, OSError, TimeoutError, LookupError) as exc:
        return await _write_provider_exception(pool, number=normalized, provider=provider0, exc=exc, now=now0, config=config0)


def _provider_fetcher_from_mapping(provider: str, provider_fetchers: Mapping[str, ProviderFetcher] | None) -> ProviderFetcher:
    if provider_fetchers is not None and provider in provider_fetchers:
        return provider_fetchers[provider]
    return get_external_metadata_fetcher(provider)


def _provider_guard_failure(provider: str, code: str) -> dict[str, Any]:
    return _empty_meta(status="failed", provider=provider, error_message=code)


def _fallback_providers(ctx: ProviderChainContext, config: ExternalMetadataConfig, requested_provider: str | None) -> tuple[str, ...]:
    if requested_provider:
        return (_normalize_provider(requested_provider),)
    return chain_for_context(ctx, config)


def _provider_guard_result(provider: str, config: ExternalMetadataConfig) -> dict[str, Any] | None:
    try:
        ensure_provider_allowed(provider, config)
    except ExternalMetadataProviderError as exc:
        code = exc.code if exc.code in {UNSUPPORTED_EXTERNAL_META_PROVIDER, DISABLED_EXTERNAL_META_PROVIDER} else str(exc)
        return _provider_guard_failure(provider, code)
    return None


def _is_clean_success(meta: dict[str, Any]) -> bool:
    return meta.get("status") in {"fresh", "stale"} and not str(meta.get("lastRefreshError") or "")


def _is_preserved_success(meta: dict[str, Any]) -> bool:
    return meta.get("status") in {"fresh", "stale"} and bool(str(meta.get("lastRefreshError") or ""))


def _is_clean_chain_cache_hit(meta: Mapping[str, Any]) -> bool:
    return meta.get("status") == "fresh" and not str(meta.get("lastRefreshError") or "").strip()


def _is_lookup_miss_failure(meta: Mapping[str, Any]) -> bool:
    if meta.get("status") != "failed":
        return False
    code = sanitize_external_meta_error(str(meta.get("errorMessage") or meta.get("error_message") or ""))
    return code in {"not_found", "provider_blocked"}


def _missing_for_unresolved_chain(providers: tuple[str, ...]) -> dict[str, Any]:
    provider = providers[0] if providers else DEFAULT_PROVIDER
    return _empty_meta(status="missing", provider=provider)


async def _disabled_fallback_response(
    pool: Any,
    *,
    number: str,
    providers: tuple[str, ...],
    now: datetime,
    requested_provider: str | None,
    config: ExternalMetadataConfig,
) -> dict[str, Any]:
    chain_cached = await get_external_meta_for_chain(pool, number, providers, now=now)
    if chain_cached.get("status") in {"fresh", "stale"}:
        return _with_refresh_error(chain_cached, "external_meta_disabled")
    provider = normalize_provider_name(providers[0] if providers else requested_provider or config.default_provider)
    return _empty_meta(status="failed", provider=provider, error_message="external_meta_disabled")


async def _refresh_provider_for_fallback(
    pool: Any,
    *,
    number: str,
    provider: str,
    config: ExternalMetadataConfig,
    force: bool,
    now: datetime,
    rate_limiter: Any | None,
    provider_fetchers: Mapping[str, ProviderFetcher] | None,
) -> dict[str, Any]:
    fetcher = _provider_fetcher_from_mapping(provider, provider_fetchers)
    return await refresh_external_meta(
        pool,
        number,
        fetcher,
        provider=provider,
        force=force,
        now=now,
        config=config,
        rate_limiter=rate_limiter,
    )


async def _refresh_provider_aliases_for_fallback(
    pool: Any,
    *,
    aliases: tuple[str, ...],
    provider: str,
    config: ExternalMetadataConfig,
    force: bool,
    now: datetime,
    rate_limiter: Any | None,
    provider_fetchers: Mapping[str, ProviderFetcher] | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    failures: list[dict[str, Any]] = []
    last_meta: dict[str, Any] | None = None
    for alias in aliases:
        meta = await _refresh_provider_for_fallback(
            pool,
            provider=provider,
            number=alias,
            config=config,
            force=force,
            now=now,
            rate_limiter=rate_limiter,
            provider_fetchers=provider_fetchers,
        )
        last_meta = meta
        if _is_clean_success(meta) or _is_preserved_success(meta):
            return meta, failures
        if meta.get("status") == "failed":
            failures.append(meta)
    return last_meta or _empty_meta(status="missing", provider=provider), failures


async def _final_fallback_result(
    pool: Any,
    *,
    number: str,
    providers: tuple[str, ...],
    now: datetime,
    requested_provider: str | None,
    fallback_success: dict[str, Any] | None,
    failures: list[dict[str, Any]],
) -> dict[str, Any]:
    if fallback_success is not None:
        return fallback_success
    chain_meta = await get_external_meta_for_chain(pool, number, providers, now=now)
    if chain_meta.get("status") in {"fresh", "stale"}:
        return chain_meta
    if failures:
        if not requested_provider and all(_is_lookup_miss_failure(meta) for meta in failures):
            return _missing_for_unresolved_chain(providers)
        return failures[0] if requested_provider else failures[-1]
    return chain_meta


async def refresh_with_fallback(
    pool: Any,
    ctx: ProviderChainContext,
    config: ExternalMetadataConfig,
    *,
    requested_provider: str | None = None,
    force: bool = False,
    now: datetime | None = None,
    rate_limiter: Any | None = None,
    provider_fetchers: Mapping[str, ProviderFetcher] | None = None,
) -> dict[str, Any]:
    now0 = now or _utc_now()
    normalized = _normalize_number(ctx.number)
    if not normalized:
        provider = _normalize_provider(requested_provider or config.default_provider)
        return _empty_meta(status="missing", provider=provider)

    aliases = _number_aliases(normalized)
    providers = _fallback_providers(ctx, config, requested_provider)
    if not config.enabled:
        return await _disabled_fallback_response(
            pool,
            number=normalized,
            providers=providers,
            now=now0,
            requested_provider=requested_provider,
            config=config,
        )

    if not force and requested_provider is None:
        chain_cached = await get_external_meta_for_chain(pool, normalized, providers, now=now0)
        if _is_clean_chain_cache_hit(chain_cached):
            return chain_cached

    fallback_success: dict[str, Any] | None = None
    failures: list[dict[str, Any]] = []
    for provider in providers:
        provider0 = normalize_provider_name(provider)
        failure = _provider_guard_result(provider0, config)
        if failure is not None:
            failures.append(failure)
            if requested_provider:
                return failure
            continue

        meta, alias_failures = await _refresh_provider_aliases_for_fallback(
            pool,
            provider=provider0,
            aliases=aliases,
            config=config,
            force=force,
            now=now0,
            rate_limiter=rate_limiter,
            provider_fetchers=provider_fetchers,
        )
        failures.extend(alias_failures)
        if _is_clean_success(meta):
            return meta
        if _is_preserved_success(meta):
            fallback_success = fallback_success or meta
            failures.append(_provider_guard_failure(provider0, str(meta.get("lastRefreshError") or "provider_error")))
            continue
        if meta.get("status") == "failed":
            failures.append(meta)
            if requested_provider:
                return meta

    return await _final_fallback_result(
        pool,
        number=normalized,
        providers=providers,
        now=now0,
        requested_provider=requested_provider,
        fallback_success=fallback_success,
        failures=failures,
    )
