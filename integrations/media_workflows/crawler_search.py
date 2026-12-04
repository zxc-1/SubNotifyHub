"""Read existing crawler pages without introducing another index."""

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceProvenance, SearchQuery, SourceOutcome
from ports.media_workflows.search import PagedSearchSource, PageProgress, SearchPosition, resume_stream
from services.crawler.item_query_handlers import parse_items_query, query_items_page
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.coordinator import SourceHits, source_status
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.stores.events import wall_time_ms


class CrawlerSearchSource(PagedSearchSource):
    def __init__(self, pool, config: SearchConfig, normalizer: ResourceNormalizer):
        self.pool = pool
        self.config = config
        self.normalizer = normalizer

    async def _add_rows(self, rows, keyword: str, page: int, query: SearchQuery, hits: SourceHits, error: str | None) -> tuple[str | None, bool]:
        """Normalize one crawler page; report whether the hit budget stopped the page."""
        for row in rows:
            if not row.get("magnet"):
                continue
            date = row.get("publish_date")
            provenance = ResourceProvenance(
                "crawler",
                keyword,
                None,
                str(row["item_id"]),
                page,
                int(date.timestamp() * 1000) if hasattr(date, "timestamp") else None,
            )
            try:
                hit = await self.normalizer.normalize(row["magnet"], row["title"], None, query, provenance)
            except MediaWorkflowError as exc:
                error = exc.code
                continue
            if not hits.add(hit):
                return error, True
        return error, False

    async def discover_pages(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int, progress: PageProgress | None) -> SourceOutcome:
        pool = await self.pool()
        if pool is None:
            return source_status("crawler", "not_configured", "CRAWLER_POOL_UNAVAILABLE")
        saved = resume_stream(progress, "crawler")
        position, prior = saved.position, saved.outcome
        hits = SourceHits(query, self.config.max_hits, prior.hits)
        pages, attempts, error, truncated = prior.pages, prior.requests, prior.error_code, prior.truncated
        for word in range(position.keyword, len(keywords)):
            keyword = keywords[word]
            cursor = position.cursor or "" if word == position.keyword else ""
            first_page = position.page if word == position.keyword else 1
            for page in range(first_page, self.config.max_pages + 1):
                if wall_time_ms() >= deadline_ms:
                    return SourceOutcome("crawler", "partial", hits.values(), attempts, pages, True, "SEARCH_BUDGET_EXCEEDED", None, {})
                if progress:
                    await progress.attempt()
                attempts += 1
                data = await query_items_page(pool, query=parse_items_query(q=keyword, cursor=cursor), has_tasks=False)
                pages += 1
                error, exceeded = await self._add_rows(data["rows"], keyword, page, query, hits, error)
                if exceeded:
                    return SourceOutcome("crawler", "partial", hits.values(), attempts, pages, True, "SEARCH_HIT_BUDGET_EXCEEDED", None, {})
                truncated |= hits.clipped_rejections
                next_cursor = data.get("next_cursor")
                more = bool(next_cursor) and next_cursor != cursor and page < self.config.max_pages
                if next_cursor and cursor == next_cursor:
                    error, truncated = "SEARCH_CURSOR_REPEATED", True
                truncated |= bool(next_cursor) and page == self.config.max_pages
                if progress:
                    next_position = SearchPosition(keyword=word, page=page + 1, cursor=next_cursor) if more else SearchPosition(keyword=word + 1)
                    await progress.save(
                        next_position,
                        SourceOutcome("crawler", "partial" if error or truncated else "success", hits.values(), attempts, pages, truncated, error, None, {}),
                    )
                if not more:
                    break
                cursor = next_cursor
        return SourceOutcome("crawler", "partial" if error or truncated else "success", hits.values(), attempts, pages, truncated, error, None, {})
