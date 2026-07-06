from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

DEFAULT_PROVIDER = "javdb"
DEFAULT_TTL_SECONDS = 7 * 24 * 3600

ProviderFetcher = Callable[[str, str], Awaitable["ExternalMetadata | dict[str, Any]"]]


@dataclass(slots=True)
class ExternalMetadata:
    number: str
    provider: str = DEFAULT_PROVIDER
    provider_url: str = ""
    title: str = ""
    release_date: str = ""
    studio: str = ""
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


def _message(exc: BaseException) -> str:
    text = str(exc).strip()
    return text or type(exc).__name__


def _normalize_number(number: Any) -> str:
    return str(number or "").strip().upper()


def _normalize_provider(provider: Any) -> str:
    return str(provider or DEFAULT_PROVIDER).strip().lower() or DEFAULT_PROVIDER


def _coerce_metadata(value: ExternalMetadata | dict[str, Any], *, number: str, provider: str) -> ExternalMetadata:
    if isinstance(value, ExternalMetadata):
        value.number = _normalize_number(value.number or number)
        value.provider = _normalize_provider(value.provider or provider)
        return value
    raw = dict(value or {})
    return ExternalMetadata(
        number=_normalize_number(raw.get("number") or number),
        provider=_normalize_provider(raw.get("provider") or provider),
        provider_url=str(raw.get("provider_url") or raw.get("providerUrl") or ""),
        title=str(raw.get("title") or ""),
        release_date=str(raw.get("release_date") or raw.get("releaseDate") or ""),
        studio=str(raw.get("studio") or ""),
        actors=list(raw.get("actors") or []),
        tags=list(raw.get("tags") or []),
        cover_url=str(raw.get("cover_url") or raw.get("coverUrl") or ""),
        preview_urls=list(raw.get("preview_urls") or raw.get("previewUrls") or []),
        summary=str(raw.get("summary") or ""),
        rating=raw.get("rating"),
        raw=_json_dict(raw.get("raw") or {}),
        sample_video_url=str(raw.get("sample_video_url") or raw.get("sampleVideoUrl") or ""),
    )


def _empty_meta(*, status: str, provider: str, error_message: str = "") -> dict[str, Any]:
    return {
        "status": status,
        "provider": provider,
        "title": "",
        "releaseDate": "",
        "studio": "",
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
        return _empty_meta(status="failed", provider=str(row.get("provider") or provider), error_message=str(row.get("error_message") or ""))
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
        "previewUrls": _json_list(row.get("preview_urls_json")),
        "providerUrl": str(row.get("provider_url") or ""),
        "fetchedAt": _iso(_parse_dt(row.get("fetched_at"))),
        "expiresAt": _iso(expires_at),
        "errorMessage": "",
        "lastRefreshError": str(row.get("error_message") or ""),
    }
    sample_video_url = str(raw.get("sample_video_url") or raw.get("sampleVideoUrl") or "")
    if sample_video_url:
        out["sampleVideoUrl"] = sample_video_url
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


async def _write_success(
    pool: Any,
    meta: ExternalMetadata,
    *,
    fetched_at: datetime,
    expires_at: datetime,
) -> None:
    raw = dict(meta.raw or {})
    if meta.sample_video_url:
        raw["sample_video_url"] = meta.sample_video_url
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


async def _write_failure(pool: Any, *, number: str, provider: str, error_message: str, failed_at: datetime, preserve_success: bool) -> None:
    if preserve_success:
        await pool.execute(
            """
            UPDATE crawler.external_metadata_cache
            SET error_message=$3,
                last_failed_at=$4,
                updated_at=CURRENT_TIMESTAMP
            WHERE provider=$1 AND number=$2
            """,
            provider,
            number,
            error_message,
            _iso(failed_at),
        )
        return

    await pool.execute(
        """
        INSERT INTO crawler.external_metadata_cache (
          provider, number, actors_json, tags_json, preview_urls_json, raw_json,
          status, error_message, last_failed_at, updated_at
        )
        VALUES ($1,$2,'[]','[]','[]','{}','failed',$3,$4,CURRENT_TIMESTAMP)
        ON CONFLICT(provider, number) DO UPDATE SET
          status='failed',
          error_message=excluded.error_message,
          last_failed_at=excluded.last_failed_at,
          updated_at=CURRENT_TIMESTAMP
        """,
        provider,
        number,
        error_message,
        _iso(failed_at),
    )


async def refresh_external_meta(
    pool: Any,
    number: str,
    provider_fetcher: ProviderFetcher,
    *,
    provider: str = DEFAULT_PROVIDER,
    force: bool = False,
    now: datetime | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> dict[str, Any]:
    now0 = now or _utc_now()
    normalized = _normalize_number(number)
    provider0 = _normalize_provider(provider)
    if not normalized:
        return _empty_meta(status="missing", provider=provider0)
    if not force:
        cached = await get_external_meta(pool, normalized, provider0, now=now0)
        if cached.get("status") == "fresh":
            return cached

    try:
        fetched = await provider_fetcher(normalized, provider0)
        meta = _coerce_metadata(fetched, number=normalized, provider=provider0)
        meta.number = normalized
        fetched_at = now0
        expires_at = fetched_at + timedelta(seconds=int(ttl_seconds or DEFAULT_TTL_SECONDS))
        await _write_success(pool, meta, fetched_at=fetched_at, expires_at=expires_at)
        return await get_external_meta(pool, normalized, provider0, now=now0)
    except (RuntimeError, ValueError, TypeError, OSError, TimeoutError) as exc:
        existing = await _load_row(pool, number=normalized, provider=provider0)
        preserve_success = str((existing or {}).get("status") or "").strip().lower() == "success"
        await _write_failure(
            pool,
            number=normalized,
            provider=provider0,
            error_message=_message(exc),
            failed_at=now0,
            preserve_success=preserve_success,
        )
        return await get_external_meta(pool, normalized, provider0, now=now0)
