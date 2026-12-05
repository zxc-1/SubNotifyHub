"""Search private Telegram channels with the session generation frozen by the caller."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceHit, ResourceProvenance, SearchQuery, SourceOutcome
from integrations.media_workflows.telegram_adapter import TelegramMessage
from ports.media_workflows.search import PagedSearchSource, PageProgress, SearchPosition, resume_stream
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.coordinator import SourceHits
from services.media_workflows.search.telegram_sessions import TelegramSessionService

_SOURCE_ID = "tg_private"
_PAGE_LIMIT = 50
_MEDIAHELP_CLOUD_TAGS = {"drive115": "pan115", "tianyiyun": "cloud189"}
_STOP_CHANNELS = frozenset(
    {
        "TELEGRAM_FLOOD_WAIT",
        "TELEGRAM_SESSION_REVOKED",
        "SEARCH_AUTH_REQUIRED",
        "CREDENTIAL_UNAVAILABLE",
        "TELEGRAM_PROXY_UNAVAILABLE",
    }
)

TelegramNormalizer = Callable[[TelegramMessage, ResourceProvenance, SearchQuery], Awaitable[tuple[ResourceHit, ...]]]


def _milliseconds() -> int:
    return time.time_ns() // 1_000_000


@dataclass
class _PrivateSearch:
    """Inputs and running totals of one private-channel search; checkpoints snapshot the totals."""

    query: SearchQuery
    keywords: tuple[str, ...]
    deadline_ms: int
    progress: PageProgress | None
    position: SearchPosition
    hits: SourceHits
    errors: dict[str, str]
    requests: int
    pages: int
    truncated: bool
    terminal: str | None = None
    retry_at: int | None = None


class TelegramPrivateSource(PagedSearchSource):
    def __init__(
        self,
        sessions: TelegramSessionService,
        config: SearchConfig,
        *,
        generation: int,
        normalizer: TelegramNormalizer,
        clock: Callable[[], int] = _milliseconds,
    ) -> None:
        self._sessions = sessions
        self._config = config
        self._generation = generation
        self._normalizer = normalizer
        self._clock = clock

    async def discover_pages(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int, progress: PageProgress | None) -> SourceOutcome:
        channels = sorted(
            (channel for channel in self._config.tg.channels if channel.enabled and channel.access == "private"),
            key=lambda channel: -channel.priority,
        )
        if not channels:
            return SourceOutcome(_SOURCE_ID, "not_configured", (), 0, 0, False, "TELEGRAM_CHANNELS_NOT_CONFIGURED", None, {})

        tagged_channels = set()
        if set(query.resource_kinds) == {"share"}:
            providers = set(query.source_providers)
            tagged_channels = {
                channel.channel_id for channel in channels if any(_MEDIAHELP_CLOUD_TAGS.get(tag, tag) in providers for tag in channel.cloud_tags)
            }

        saved = resume_stream(progress, _SOURCE_ID)
        position, prior = saved.position, saved.outcome
        state = _PrivateSearch(
            query,
            keywords[: self._config.max_keywords],
            deadline_ms,
            progress,
            position,
            SourceHits(query, self._config.max_hits, prior.hits),
            dict(prior.channel_errors),
            prior.requests,
            prior.pages,
            prior.truncated,
        )
        for channel_index in range(position.channel, len(channels)):
            channel = channels[channel_index]
            if state.terminal:
                break
            # Checkpoints refer to positions in the full priority-ordered channel list.
            if tagged_channels and channel.channel_id not in tagged_channels:
                continue
            if (outcome := await self._search_channel(state, channel_index, channel)) is not None:
                return outcome
        return await self._finish(state)

    async def _save(self, state: _PrivateSearch, next_position: SearchPosition) -> None:
        if state.progress:
            clipped = state.truncated or state.hits.clipped_rejections
            await state.progress.save(
                next_position,
                SourceOutcome(
                    _SOURCE_ID,
                    "partial" if state.errors or clipped else "success",
                    state.hits.values(),
                    state.requests,
                    state.pages,
                    clipped,
                    state.terminal,
                    state.retry_at,
                    state.errors.copy(),
                ),
            )

    async def _search_channel(self, state: _PrivateSearch, channel_index: int, channel) -> SourceOutcome | None:
        """Search every keyword of one channel; an outcome is returned only when the session identity changed."""
        position = state.position
        first_word = position.keyword if channel_index == position.channel else 0
        for word in range(first_word, len(state.keywords)):
            if (outcome := await self._search_keyword(state, channel_index, channel, word)) is not None:
                return outcome
            if state.terminal or channel.channel_id in state.errors:
                break
        return None

    async def _search_keyword(self, state: _PrivateSearch, channel_index: int, channel, word: int) -> SourceOutcome | None:
        position, keywords = state.position, state.keywords
        keyword = keywords[word]
        resumed = (channel_index, word) == (position.channel, position.keyword)
        offset = position.cursor or 0 if resumed else 0
        first_page = position.page if resumed else 1
        for page in range(first_page, self._config.max_pages + 1):
            remaining = (state.deadline_ms - self._clock()) / 1000
            if remaining <= 0:
                state.terminal = "SEARCH_BUDGET_EXCEEDED"
                state.truncated = True
                break
            if state.progress:
                await state.progress.attempt()
            try:
                state.requests += 1
                async with asyncio.timeout(min(remaining, self._config.request_timeout_seconds)):
                    messages = await self._sessions.search_messages(
                        self._generation,
                        channel.channel_id,
                        keyword,
                        _PAGE_LIMIT,
                        offset,
                    )
            except TimeoutError:
                state.errors[channel.channel_id] = "SEARCH_SOURCE_TIMEOUT"
                await self._save(state, SearchPosition(channel=channel_index + 1))
                break
            except MediaWorkflowError as exc:
                state.errors[channel.channel_id] = exc.code
                if exc.code == "SESSION_IDENTITY_CHANGED":
                    return SourceOutcome(_SOURCE_ID, "failed", (), state.requests, state.pages, False, exc.code, None, state.errors)
                if exc.code in _STOP_CHANNELS:
                    state.terminal = exc.code
                    state.retry_at = (exc.details or {}).get("retry_at_ms")
                else:
                    await self._save(state, SearchPosition(channel=channel_index + 1))
                break

            state.pages += 1
            await self._normalize_page(state, channel, keyword, page, messages)
            if state.terminal:
                break
            more = len(messages) >= _PAGE_LIMIT and page < self._config.max_pages
            state.truncated |= len(messages) >= _PAGE_LIMIT and page == self._config.max_pages
            if more:
                offset = min(message.message_id for message in messages)
                await self._save(state, SearchPosition(channel=channel_index, keyword=word, page=page + 1, cursor=offset))
            else:
                next_word = word + 1 < len(keywords) and channel.channel_id not in state.errors
                await self._save(state, SearchPosition(channel=channel_index, keyword=word + 1) if next_word else SearchPosition(channel=channel_index + 1))
                break
        return None

    async def _normalize_page(self, state: _PrivateSearch, channel, keyword: str, page: int, messages) -> None:
        for message in messages:
            provenance = ResourceProvenance(
                _SOURCE_ID,
                keyword,
                channel.channel_id,
                str(message.message_id),
                page,
                message.published_at_ms,
            )
            try:
                async with asyncio.timeout(max(0, state.deadline_ms - self._clock()) / 1000):
                    normalized = await self._normalizer(message, provenance, state.query)
            except TimeoutError:
                state.terminal = "SEARCH_BUDGET_EXCEEDED"
                state.truncated = True
                break
            except MediaWorkflowError as exc:
                state.errors[channel.channel_id] = exc.code
                continue
            for hit in normalized:
                if not state.hits.add(hit):
                    state.terminal = "SEARCH_HIT_BUDGET_EXCEEDED"
                    state.truncated = True
                    break
            if state.terminal:
                break

    async def _finish(self, state: _PrivateSearch) -> SourceOutcome:
        found = state.hits.values()
        state.truncated |= state.hits.clipped_rejections
        if found and await self._sessions.generation() != self._generation:
            return SourceOutcome(_SOURCE_ID, "failed", (), state.requests, state.pages, False, "SESSION_IDENTITY_CHANGED", None, state.errors)

        if state.terminal in {"SEARCH_AUTH_REQUIRED", "CREDENTIAL_UNAVAILABLE"} and not found:
            status = "not_configured"
        elif state.terminal or state.errors:
            status = "partial" if state.pages else "failed"
        else:
            status = "partial" if state.truncated else "success"
        return SourceOutcome(_SOURCE_ID, status, found, state.requests, state.pages, state.truncated, state.terminal, state.retry_at, state.errors)
