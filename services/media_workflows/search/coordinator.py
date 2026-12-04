"""Ordered discovery with budgeted, independently reported source attempts."""

import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from itertools import chain, islice

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceHit, SearchQuery, SearchResult, SourceOutcome
from ports.media_workflows.search import PagedSearchSource, PageProgress, SearchSourcePort
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.policy import DISCOVERY_REJECTION, effective_providers, filter_reason, plan_sources
from services.media_workflows.search.query_planner import QueryPlanner
from services.media_workflows.search.site_links import PUBLIC_SEARCH_PAGES
from services.media_workflows.stores.events import wall_time_ms

_LOG = logging.getLogger(__name__)
_LOCAL_SOURCES = frozenset({"crawler", "manual"})


def source_status(source: str, status: str, code: str) -> SourceOutcome:
    return SourceOutcome(source, status, (), 0, 0, False, code, None, {})


def merge_hit(hits: dict[str, ResourceHit], hit: ResourceHit, limit: int | None = None) -> bool:
    prior = hits.get(hit.hit_id)
    if prior is not None:
        better_evidence = DISCOVERY_REJECTION in prior.source_ref and DISCOVERY_REJECTION not in hit.source_ref
        # Keep the operator's file proof with its own movie evidence and sealed magnet.
        pinned_movie = hit.source_ref.get("expected_file") and hit.evidence.episodes and not prior.source_ref.get("expected_file")
        base = hit if hit.access_state == "ready" and (prior.access_state != "ready" or better_evidence or pinned_movie) else prior
        hits[hit.hit_id] = replace(base, provenance=tuple(dict.fromkeys((*prior.provenance, *hit.provenance))))
    elif limit is None or len(hits) < limit:
        hits[hit.hit_id] = hit
    else:
        return False
    return True


class SourceHits:
    """Keep potentially usable resources ahead of bounded rejection samples."""

    def __init__(self, query: SearchQuery, limit: int, initial: tuple[ResourceHit, ...] = ()) -> None:
        self._query = query
        self._limit = limit
        self._eligible: dict[str, ResourceHit] = {}
        self._excluded: dict[str, ResourceHit] = {}
        self._rejected: dict[str, ResourceHit] = {}
        self._clipped_rejections = False
        for hit in initial:
            self.add(hit)

    def add(self, hit: ResourceHit) -> bool:
        if filter_reason(hit, self._query) is not None:
            merge_hit(self._excluded, hit, self._limit)
            return True
        if DISCOVERY_REJECTION in hit.source_ref and hit.hit_id not in self._eligible:
            self._clipped_rejections |= not merge_hit(self._rejected, hit, self._limit)
            return True
        if not merge_hit(self._eligible, hit, self._limit):
            return False
        if prior := self._rejected.pop(hit.hit_id, None):
            merge_hit(self._eligible, prior)
        return True

    @property
    def clipped_rejections(self) -> bool:
        return self._clipped_rejections or len(self._eligible) + len(self._rejected) > self._limit

    def values(self) -> tuple[ResourceHit, ...]:
        return tuple(islice(chain(self._eligible.values(), self._rejected.values(), self._excluded.values()), self._limit))


def _unsearched_outcome(source, adapter: SearchSourcePort | None, progress: PageProgress | None, started: int, deadline: int) -> SourceOutcome:
    """Outcome of a planned source that is not searched: excluded, unconfigured, or past the budget."""
    if source.excluded_reason:
        return source_status(source.source_id, "skipped", source.excluded_reason)
    if adapter is None:
        return source_status(source.source_id, "not_configured", "SEARCH_NOT_CONFIGURED")
    return (
        progress.partial("SEARCH_BUDGET_EXCEEDED")
        if progress
        else replace(source_status(source.source_id, "partial", "SEARCH_BUDGET_EXCEEDED"), truncated=True)
    )


def _source_error_outcome(source_id: str, exc: MediaWorkflowError, progress: PageProgress | None) -> SourceOutcome:
    status = "not_configured" if exc.code in {"SEARCH_AUTH_REQUIRED", "CREDENTIAL_UNAVAILABLE", "SEARCH_SDK_REQUIRED"} else "failed"
    outcome = replace(source_status(source_id, status, exc.code), retry_at_ms=(exc.details or {}).get("retry_at_ms"))
    if progress and exc.code in {"SEARCH_HIT_BUDGET_EXCEEDED", "SEARCH_RESULT_BUDGET_EXCEEDED"}:
        outcome = progress.partial(exc.code)
    return outcome


def _tally_hits(hits, query: SearchQuery, all_hits: dict[str, ResourceHit], limit: int) -> tuple[Counter[str], Counter[str], bool]:
    """Merge one source's hits and count kinds and filter reasons; the flag reports hits dropped by the budget."""
    resource_kinds: Counter[str] = Counter()
    filter_reasons: Counter[str] = Counter()
    clipped = False
    for hit in hits:
        resource_kinds[hit.resource_kind] += 1
        if reason := filter_reason(hit, query):
            filter_reasons[reason] += 1
        else:
            if reason := hit.source_ref.get(DISCOVERY_REJECTION):
                filter_reasons[reason] += 1
            if not merge_hit(all_hits, hit, limit):
                filter_reasons["SEARCH_HIT_BUDGET_EXCEEDED"] += 1
                clipped = True
    return resource_kinds, filter_reasons, clipped


def _aggregate(outcomes: tuple[SourceOutcome, ...], truncated: bool) -> str:
    states = {outcome.status for outcome in outcomes} - {"skipped"}
    if not states:
        return "not_configured"
    if states == {"success"} and not truncated:
        return "success"
    if states.intersection({"success", "partial"}) or truncated:
        return "partial"
    if states == {"unsupported"}:
        return "unsupported"
    return "failed"


class SearchCoordinator:
    def __init__(
        self,
        config: SearchConfig,
        sources: Mapping[str, SearchSourcePort],
        *,
        rapid_providers: tuple[str, ...] = (),
        clock: Callable[[], int] = wall_time_ms,
        on_source: Callable[[int, SourceOutcome], Awaitable[SourceOutcome | None]] | None = None,
        before_source: Callable[[int, str, int], Awaitable[int]] | None = None,
    ) -> None:
        self.config = config
        self.sources = sources
        self.rapid_providers = rapid_providers
        self.clock = clock
        self.on_source = on_source
        self.before_source = before_source

    async def search(
        self,
        query: SearchQuery,
        *,
        source_override: tuple[str, ...] | None = None,
        provider_override: tuple[str, ...] | None = None,
        restored: Mapping[int, SourceOutcome] | None = None,
        deadline_ms: int | None = None,
        page_progress: Mapping[int, PageProgress] | None = None,
    ) -> SearchResult:
        plan = plan_sources(self.config, source_override if source_override is not None else query.requested_sources or None)
        providers = effective_providers(
            query.enable_rapid,
            self.rapid_providers,
            provider_override if provider_override is not None else query.source_providers or None,
            query.target_provider,
        )
        query = replace(query, source_providers=providers)
        words = QueryPlanner.build(query, self.config.max_keywords)
        deadline = deadline_ms if deadline_ms is not None else self.clock() + self.config.budget_seconds * 1000
        restored = restored or {}
        remaining = sum(rank not in restored and source.excluded_reason is None and source.source_id in self.sources for rank, source in enumerate(plan, 1))
        outcomes, all_hits = [], {}
        truncated = False
        for rank, source in enumerate(plan, 1):
            source_id = source.source_id
            started = self.clock()
            adapter = self.sources.get(source_id)
            progress = (page_progress or {}).get(rank)
            if rank in restored:
                outcome = restored[rank]
            elif source.excluded_reason or adapter is None or started >= deadline:
                outcome = _unsearched_outcome(source, adapter, progress, started, deadline)
            else:
                source_deadline = await self._source_deadline(rank, source_id, started, deadline, remaining)
                remaining -= 1
                try:
                    left = source_deadline - self.clock()
                    if left <= 0:
                        raise TimeoutError
                    async with asyncio.timeout(left / 1000):
                        outcome = await self._discover(adapter, query, words, source_id, source_deadline, progress)
                    if outcome.source_id != source_id:
                        outcome = source_status(source_id, "failed", "SEARCH_SOURCE_INVALID")
                except TimeoutError:
                    outcome = (
                        progress.partial("SEARCH_SOURCE_TIMEOUT")
                        if progress and progress.has_pages
                        else replace(source_status(source_id, "failed", "SEARCH_SOURCE_TIMEOUT"), truncated=True)
                    )
                except MediaWorkflowError as exc:
                    if exc.code in {"LEASE_LOST", "JOB_CANCELLED"}:
                        raise
                    outcome = _source_error_outcome(source_id, exc, progress)
                except Exception:
                    outcome = source_status(source_id, "failed", "SEARCH_SOURCE_FAILED")
            if self.on_source and rank not in restored:
                outcome = await self.on_source(rank, outcome) or outcome
            resource_kinds, filter_reasons, clipped = _tally_hits(outcome.hits, query, all_hits, self.config.max_hits)
            truncated |= clipped
            outcomes.append(outcome)
            _LOG.info(
                "Media search source completed",
                extra={
                    "source_id": source_id,
                    "source_rank": rank,
                    "status": outcome.status,
                    "code": outcome.error_code,
                    "requests": outcome.requests,
                    "pages": outcome.pages,
                    "duration_ms": self.clock() - started,
                    "enable_rapid": query.enable_rapid,
                    "resource_kind_counts": dict(resource_kinds),
                    "filter_reason_counts": dict(filter_reasons),
                },
            )
        frozen = tuple(outcomes)
        truncated |= any(outcome.truncated for outcome in frozen)
        return SearchResult(tuple(all_hits.values()), _aggregate(frozen, truncated), frozen, truncated)

    async def _source_deadline(self, rank: int, source_id: str, started: int, deadline: int, remaining: int) -> int:
        """Split the remaining search budget evenly across the sources still to run."""
        allocation = max(1, (deadline - started) // remaining)
        if source_id in _LOCAL_SOURCES:
            allocation = min(allocation, 5_000)
        source_deadline = started + allocation
        if self.before_source:
            source_deadline = await self.before_source(rank, source_id, source_deadline)
        return source_deadline

    async def _discover(
        self,
        adapter: SearchSourcePort,
        query: SearchQuery,
        words: tuple[str, ...],
        source_id: str,
        source_deadline: int,
        progress: PageProgress | None,
    ) -> SourceOutcome:
        by_tmdb = source_id in PUBLIC_SEARCH_PAGES and self.config.site_access_mode(source_id) == "api"
        keywords = () if by_tmdb else words
        if not by_tmdb and getattr(progress, "uses_legacy_season_keywords", False):
            keywords = QueryPlanner.build(query, self.config.max_keywords, legacy_season_keywords=True)
        if progress is not None and isinstance(adapter, PagedSearchSource):
            return await adapter.discover_pages(query, keywords, source_deadline, progress)
        return await adapter.discover(query, keywords, source_deadline)
