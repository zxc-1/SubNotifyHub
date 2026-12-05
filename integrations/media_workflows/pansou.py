"""Pansou's documented /api/search merge response."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime

import httpx

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceProvenance, SearchQuery, SourceOutcome
from integrations.media_workflows.rate_limit import retry_after_at_ms
from ports.media_workflows.search import PagedSearchSource, PageProgress, SearchPosition, resume_stream
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.coordinator import SourceHits, source_status
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.search.site_links import public_search_term
from services.media_workflows.stores.events import wall_time_ms

_CLOUD_TYPES = {"pan115": "115", "quark": "quark", "uc": "uc", "aliyun": "aliyun", "pan123": "123", "cloud189": "tianyi", "baidu": "baidu"}


def _malformed() -> MediaWorkflowError:
    return MediaWorkflowError("SEARCH_SCHEMA_UNSUPPORTED", "Pansou merge response did not match the expected schema")


def _merged_rows(merged: dict) -> list[dict]:
    rows = []
    for kind, values in merged.items():
        if not isinstance(values, list):
            raise _malformed()
        for row in values:
            if not isinstance(row, dict) or not isinstance(row.get("url"), str) or not row["url"]:
                raise _malformed()
            if any(row.get(key) is not None and not isinstance(row[key], str) for key in ("note", "password", "datetime", "source")):
                raise _malformed()
            rows.append(
                {
                    "reported_type": kind,
                    "url": row["url"],
                    "title": row.get("note") or "",
                    "password": row.get("password"),
                    "datetime": row.get("datetime"),
                    "source": row.get("source"),
                }
            )
    return rows


def parse_pansou_response(payload: dict) -> list[dict]:
    if not isinstance(payload, dict) or type(payload.get("code")) is not int:
        raise _malformed()
    if payload["code"] != 0:
        raise MediaWorkflowError("PANSOU_SEARCH_REJECTED", "Pansou returned a search error")
    data = payload.get("data")
    if not isinstance(data, dict) or type(data.get("total")) is not int or data["total"] < 0:
        raise _malformed()
    if "merged_by_type" not in data and data["total"] == 0:
        return []
    merged = data.get("merged_by_type")
    if not isinstance(merged, dict):
        raise _malformed()
    rows = _merged_rows(merged)
    if data["total"] and not rows:
        raise _malformed()
    return rows


def _cloud_types(query: SearchQuery) -> list[str]:
    kinds = [_CLOUD_TYPES[provider] for provider in query.source_providers if provider in _CLOUD_TYPES and "share" in query.resource_kinds]
    if "magnet" in query.resource_kinds:
        kinds.append("magnet")
    return kinds


def _date(value: str | None) -> int | None:
    if not value:
        return None
    try:
        published = datetime.fromisoformat(value)
    except ValueError:
        return None
    return int(published.timestamp() * 1000) if published.tzinfo else None


class PansouSource(PagedSearchSource):
    def __init__(
        self,
        config: SearchConfig,
        normalizer: ResourceNormalizer,
        *,
        get: Callable[[str, dict, float], Awaitable[httpx.Response]] | None = None,
        clock: Callable[[], int] = wall_time_ms,
    ) -> None:
        self.config = config
        self.normalizer = normalizer
        self.get = get or self._get
        self.clock = clock

    @staticmethod
    async def _get(url: str, params: dict, timeout: float) -> httpx.Response:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False, follow_redirects=False) as client:
            async with client.stream("GET", url, params=params) as response:
                chunks = bytearray()
                async for data in response.aiter_bytes(chunk_size=8192):
                    chunks.extend(data)
                    if len(chunks) > 1_048_576:
                        raise MediaWorkflowError("SEARCH_RESPONSE_TOO_LARGE", "Pansou response exceeds size budget")

                # The buffered body is decoded and no longer uses the upstream framing.
                headers = response.headers.copy()
                for name in ("Content-Encoding", "Content-Length", "Transfer-Encoding"):
                    headers.pop(name, None)
                return httpx.Response(response.status_code, headers=headers, content=bytes(chunks))

    async def _add_rows(self, rows: list[dict], keyword: str, page: int, query: SearchQuery, hits: SourceHits, error: str | None) -> tuple[str | None, bool]:
        """Normalize one Pansou page; report whether the hit budget stopped the page."""
        for row in rows:
            provenance = ResourceProvenance(
                "pansou", keyword, None, None, page, _date(row["datetime"]), upstream_source=public_search_term(row["source"] or "") or None
            )
            try:
                hit = await self.normalizer.normalize(row["url"], row["title"], row["password"], query, provenance)
            except MediaWorkflowError as exc:
                error = exc.code
                continue
            if not hits.add(hit):
                return error, True
        return error, False

    async def discover_pages(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int, progress: PageProgress | None) -> SourceOutcome:
        config = self.config.pansou
        if not config.base_url:
            return source_status("pansou", "not_configured", "SEARCH_NOT_CONFIGURED")
        url = config.base_url.rstrip("/") + "/api/search"
        kinds = _cloud_types(query)
        saved = resume_stream(progress, "pansou")
        hits = SourceHits(query, self.config.max_hits, saved.outcome.hits)
        error = saved.outcome.error_code
        retry_at = None
        requests, pages, truncated = saved.outcome.requests, saved.outcome.pages, saved.outcome.truncated
        for word in range(saved.position.keyword, min(self.config.max_keywords, len(keywords))):
            keyword = keywords[word]
            left = (deadline_ms - self.clock()) / 1000
            if left <= 0:
                error, truncated = "SEARCH_BUDGET_EXCEEDED", True
                break
            params = {"kw": keyword, "res": "merge", "src": config.src, "refresh": str(config.refresh).lower()}
            params.update(
                {
                    key: ",".join(values)
                    for key, values in (
                        ("plugins", config.plugins),
                        ("channels", config.channels),
                        ("cloud_types", kinds),
                    )
                    if values
                }
            )
            if progress:
                await progress.attempt()
            try:
                requests += 1
                timeout = min(self.config.request_timeout_seconds, left)
                async with asyncio.timeout(timeout):
                    response = await self.get(url, params, timeout)
                if response.status_code == 429:
                    error = "PROVIDER_RATE_LIMITED"
                    retry_at = retry_after_at_ms(response, self.clock())
                    break
                if response.status_code != 200:
                    raise MediaWorkflowError("PANSOU_HTTP_ERROR", "Pansou HTTP request failed")
                rows = parse_pansou_response(response.json())
            except TimeoutError:
                error, truncated = "SEARCH_SOURCE_TIMEOUT", True
                break
            except (httpx.HTTPError, ValueError, MediaWorkflowError) as exc:
                error = getattr(exc, "code", "SEARCH_SCHEMA_UNSUPPORTED" if isinstance(exc, ValueError) else "PANSOU_HTTP_ERROR")
                break
            pages += 1
            error, exceeded = await self._add_rows(rows, keyword, pages, query, hits, error)
            if exceeded:
                return SourceOutcome("pansou", "partial", hits.values(), requests, pages, True, error, None, {})
            truncated |= hits.clipped_rejections
            if progress:
                await progress.save(
                    SearchPosition(keyword=word + 1),
                    SourceOutcome("pansou", "partial" if error or truncated else "success", hits.values(), requests, pages, truncated, error, None, {}),
                )
        status = ("partial" if pages else "failed") if error else "partial" if truncated else "success"
        return SourceOutcome("pansou", status, hits.values(), requests, pages, truncated, error, retry_at, {})
