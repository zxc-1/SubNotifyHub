"""Public Telegram channel search with bounded concurrent pagination."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceProvenance, SearchQuery, SourceOutcome
from integrations.media_workflows.rate_limit import retry_after_at_ms
from integrations.media_workflows.tg_message_parser import parse_tg_messages
from ports.media_workflows.search import PagedSearchSource, PageProgress, SearchPosition, resume_stream
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.coordinator import SourceHits, source_status
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.stores.events import wall_time_ms

_CHANNEL = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
FetchPage = Callable[[str, float], Awaitable[httpx.Response]]
_ChannelResult = tuple[SourceHits, int, int, bool, str | None, int | None]


@dataclass(slots=True)
class _ChannelRun:
    """Counters carried across the keywords and pages of one public channel."""

    hits: SourceHits
    requests: int
    pages: int
    truncated: bool
    error: str | None

    def result(self, truncated: bool, code: str | None, retry_at_ms: int | None = None) -> _ChannelResult:
        return self.hits, self.requests, self.pages, truncated, code, retry_at_ms


class TelegramPublicSource(PagedSearchSource):
    def __init__(self, config: SearchConfig, normalizer: ResourceNormalizer, fetch: FetchPage, *, clock: Callable[[], int] = wall_time_ms):
        self.config = config
        self.normalizer = normalizer
        self.fetch = fetch
        self.clock = clock

    async def _channel(
        self,
        channel: str,
        query: SearchQuery,
        keywords: tuple[str, ...],
        deadline_ms: int,
        progress: PageProgress | None,
        stream: int,
    ) -> tuple[SourceHits, int, int, bool, str | None, int | None]:
        saved = resume_stream(progress, "tg_public", stream)
        position, prev = saved.position, saved.outcome
        hits = SourceHits(query, self.config.max_hits, prev.hits)
        if saved.done:
            return hits, prev.requests, prev.pages, prev.truncated, prev.error_code, prev.retry_at_ms
        if _CHANNEL.fullmatch(channel) is None:
            return hits, 0, 0, False, "TELEGRAM_INVALID_PUBLIC_CHANNEL", None
        run = _ChannelRun(hits, prev.requests, prev.pages, prev.truncated, prev.error_code)
        for word in range(position.keyword, len(keywords)):
            cursor = position.cursor if word == position.keyword else None
            first_page = position.page if word == position.keyword else 1
            stop = await self._keyword_pages(run, channel, query, keywords[word], word, cursor, first_page, deadline_ms, progress, stream)
            if stop is not None:
                return stop
        return run.result(run.truncated, run.error)

    async def _keyword_pages(
        self,
        run: _ChannelRun,
        channel: str,
        query: SearchQuery,
        keyword: str,
        word: int,
        cursor: int | None,
        first_page: int,
        deadline_ms: int,
        progress: PageProgress | None,
        stream: int,
    ) -> _ChannelResult | None:
        """Page through one keyword; return the channel result only when the channel must stop."""
        for page in range(first_page, self.config.max_pages + 1):
            left = (deadline_ms - self.clock()) / 1000
            if left <= 0:
                return run.result(True, "SEARCH_BUDGET_EXCEEDED")
            params = {"q": keyword}
            if cursor is not None:
                params["before"] = str(cursor)
            url = f"{self.config.tg.base_url.rstrip('/')}/{channel}?{urlencode(params)}"
            if progress:
                await progress.attempt()
            stop, messages = await self._fetch_messages(run, channel, url, left)
            if stop is not None:
                return stop

            run.pages += 1
            if not messages:
                if progress:
                    await progress.save(
                        SearchPosition(keyword=word + 1),
                        SourceOutcome("tg_public", "partial", run.hits.values(), run.requests, run.pages, run.truncated, run.error, None, {}),
                        stream=stream,
                    )
                return None
            next_cursor = min(message["message_id"] for message in messages)
            if cursor is not None and next_cursor >= cursor:
                return run.result(True, "TELEGRAM_CURSOR_REPEATED")
            if await self._add_messages(run, messages, query, keyword, channel, page):
                return run.result(True, "SEARCH_HIT_BUDGET_EXCEEDED")
            run.truncated |= run.hits.clipped_rejections
            cursor = next_cursor
            if progress:
                more = page < self.config.max_pages
                next_position = SearchPosition(keyword=word, page=page + 1, cursor=cursor) if more else SearchPosition(keyword=word + 1)
                await progress.save(
                    next_position,
                    SourceOutcome("tg_public", "partial", run.hits.values(), run.requests, run.pages, run.truncated or not more, run.error, None, {}),
                    stream=stream,
                )
        run.truncated = True
        return None

    async def _fetch_messages(self, run: _ChannelRun, channel: str, url: str, left: float) -> tuple[_ChannelResult | None, list[dict] | None]:
        """Return (channel result to stop with, parsed channel messages) for one page request."""
        try:
            run.requests += 1
            timeout = min(self.config.request_timeout_seconds, left)
            async with asyncio.timeout(timeout):
                response = await self.fetch(url, timeout)
            if response.status_code == 429:
                return run.result(run.truncated, "PROVIDER_RATE_LIMITED", retry_after_at_ms(response, self.clock())), None
            if response.status_code != 200:
                raise MediaWorkflowError("TELEGRAM_PUBLIC_HTTP_ERROR", "Telegram public channel request failed")
            body = response.content
            if len(body) > 1_048_576:
                raise MediaWorkflowError("SEARCH_RESPONSE_TOO_LARGE", "Telegram page exceeds size budget")
            if b"tgme_" not in body:
                raise MediaWorkflowError("SEARCH_SCHEMA_UNSUPPORTED", "Telegram channel HTML was unexpected")
            messages = parse_tg_messages(body, channel, cloud_patterns=self.config.tg.cloud_patterns)
        except TimeoutError:
            return run.result(True, "SEARCH_SOURCE_TIMEOUT"), None
        except (httpx.HTTPError, MediaWorkflowError) as exc:
            return run.result(run.truncated, getattr(exc, "code", "TELEGRAM_NETWORK_UNAVAILABLE")), None
        return None, messages

    async def _add_messages(self, run: _ChannelRun, messages: list[dict], query: SearchQuery, keyword: str, channel: str, page: int) -> bool:
        """Normalize every resource of one page; return True when the hit budget is exhausted."""
        for message in messages:
            provenance = ResourceProvenance(
                "tg_public",
                keyword,
                channel,
                str(message["message_id"]),
                page,
                message["published_at_ms"],
            )
            for resource in message["resources"]:
                try:
                    hit = await self.normalizer.normalize(resource["url"], resource["title"], resource["password"], query, provenance)
                except MediaWorkflowError as exc:
                    run.error = exc.code
                    continue
                if not run.hits.add(hit):
                    return True
        return False

    async def discover_pages(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int, progress: PageProgress | None) -> SourceOutcome:
        channels = sorted(
            (channel for channel in self.config.tg.channels if channel.enabled and channel.access == "public"),
            key=lambda channel: -channel.priority,
        )
        if not channels or not self.config.tg.base_url:
            return source_status("tg_public", "not_configured", "TELEGRAM_CHANNELS_NOT_CONFIGURED")
        limiter = asyncio.Semaphore(self.config.tg.channel_concurrency)

        async def collect(index: int, channel_id: str):
            async with limiter:
                result = await self._channel(channel_id.removeprefix("@"), query, keywords, deadline_ms, progress, index)
                if progress and not ((saved := progress.stream(index)) and saved.done):
                    found, requests, pages, clipped, error, retry = result
                    outcome = SourceOutcome(
                        "tg_public",
                        "partial" if error or clipped else "success",
                        found.values(),
                        requests,
                        pages,
                        clipped,
                        error,
                        retry,
                        {channel_id: error} if error else {},
                    )
                    await progress.save(SearchPosition(keyword=len(keywords)), outcome, stream=index, done=True)
                return result

        tasks = [asyncio.create_task(collect(index, channel.channel_id)) for index, channel in enumerate(channels)]
        try:
            results = await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        errors, hits = {}, SourceHits(query, self.config.max_hits)
        requests = pages = 0
        truncated = False
        retry_at = None
        for channel, (found, attempted, completed, clipped, error, channel_retry) in zip(channels, results, strict=True):
            requests += attempted
            pages += completed
            truncated |= clipped
            if error:
                errors[channel.channel_id] = error
            if channel_retry is not None:
                retry_at = max(retry_at or 0, channel_retry)
            for hit in found.values():
                truncated |= not hits.add(hit)
        truncated |= hits.clipped_rejections
        status = ("partial" if pages else "failed") if errors else "partial" if truncated else "success"
        code = "PROVIDER_RATE_LIMITED" if retry_at is not None else next(iter(errors.values()), None)
        return SourceOutcome("tg_public", status, hits.values(), requests, pages, truncated, code, retry_at, errors)
