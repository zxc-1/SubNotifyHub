"""Resource discovery interfaces."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from domain.media_workflows.search import SearchQuery, SearchResult, SourceOutcome


class ResourceSearchPort(Protocol):
    async def search(self, query: SearchQuery) -> SearchResult: ...


class SearchSourcePort(Protocol):
    async def discover(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int) -> SourceOutcome:
        """Discover resources without unlocking or acquiring them."""
        ...


class BuiltinSearchSourcesPort(Protocol):
    """Discovery adapters supplied by the composition root; ``search`` is the frozen search section, ``normalizer`` the hit normalizer."""

    def manual(self, sources: Sequence[dict], normalizer: Any, max_attempted: int, *, owner_ref: str) -> SearchSourcePort: ...

    def discovery(
        self,
        search: Any,
        normalizer: Any,
        *,
        manual_sources: Sequence[dict],
        manual_owner_ref: str,
        crawler_pool: Callable[[], Awaitable[object]] | None,
    ) -> dict[str, SearchSourcePort]: ...


@dataclass(frozen=True, slots=True)
class SearchPosition:
    """Next address in the adapter's frozen channel, keyword and page order."""

    channel: int = 0
    keyword: int = 0
    page: int = 1
    cursor: str | int | None = None
    observed: int = 0
    total: int | None = None
    account_key: str | None = None
    recognized: bool = False


@dataclass(frozen=True, slots=True)
class SearchStream:
    position: SearchPosition
    outcome: SourceOutcome
    done: bool = False


class PageProgress(Protocol):
    @property
    def has_pages(self) -> bool: ...

    def stream(self, index: int = 0) -> SearchStream | None: ...

    async def attempt(self) -> None: ...

    async def save(self, position: SearchPosition, outcome: SourceOutcome, *, stream: int = 0, done: bool = False) -> None: ...

    def partial(self, reason: str) -> SourceOutcome: ...


def resume_stream(progress: PageProgress | None, source_id: str, index: int = 0) -> SearchStream:
    if progress is not None and (saved := progress.stream(index)):
        return saved
    return SearchStream(SearchPosition(), SourceOutcome(source_id, "success", (), 0, 0, False, None, None, {}))


class PagedSearchSource:
    async def discover(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int) -> SourceOutcome:
        return await self.discover_pages(query, keywords, deadline_ms, None)

    async def discover_pages(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int, progress: PageProgress | None) -> SourceOutcome:
        raise NotImplementedError
