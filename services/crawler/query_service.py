from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from fastapi import Request

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


class GetPoolFn(Protocol):
    async def __call__(self, request: Request) -> Any: ...


class RespErrFn(Protocol):
    def __call__(
        self,
        code: str,
        message: str = "",
        *,
        meta: dict[str, Any] | None = None,
        details: Any = None,
    ) -> dict[str, Any]: ...


class DeliveryTasksTableExistsFn(Protocol):
    async def __call__(self, pool: Any) -> bool: ...


class ParseItemsQueryFn(Protocol):
    def __call__(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        cursor: str = "",
        q: str = "",
        source: str = "",
        section: str = "",
        status: str = "",
        range: str = "all",
        sort: str = "newest",
    ) -> dict[str, Any]: ...


class QueryItemsPageFn(Protocol):
    async def __call__(self, pool: Any, *, query: dict[str, Any], has_tasks: bool) -> dict[str, Any]: ...


class MapItemRowFn(Protocol):
    def __call__(self, row: dict[str, Any]) -> dict[str, Any]: ...


class BuildItemsResponseFn(Protocol):
    def __call__(self, page: dict[str, Any], *, query: dict[str, Any]) -> dict[str, Any]: ...


class UtcNowFn(Protocol):
    def __call__(self) -> datetime: ...


@dataclass(frozen=True)
class CrawlerQueryServiceContext:
    get_pool: GetPoolFn
    resp_err: RespErrFn
    delivery_tasks_table_exists: DeliveryTasksTableExistsFn
    parse_items_query: ParseItemsQueryFn
    items_query_error_cls: type[Exception]
    query_items_page: QueryItemsPageFn
    map_item_row: MapItemRowFn
    build_items_response: BuildItemsResponseFn
    utc_now: UtcNowFn


class CrawlerQueryService:
    def __init__(
        self,
        *,
        get_pool: GetPoolFn,
        resp_err: RespErrFn,
        delivery_tasks_table_exists: DeliveryTasksTableExistsFn,
        parse_items_query: ParseItemsQueryFn,
        items_query_error_cls: type[Exception],
        query_items_page: QueryItemsPageFn,
        map_item_row: MapItemRowFn,
        build_items_response: BuildItemsResponseFn,
        utc_now: UtcNowFn,
    ) -> None:
        self.context = CrawlerQueryServiceContext(
            get_pool=get_pool,
            resp_err=resp_err,
            delivery_tasks_table_exists=delivery_tasks_table_exists,
            parse_items_query=parse_items_query,
            items_query_error_cls=items_query_error_cls,
            query_items_page=query_items_page,
            map_item_row=map_item_row,
            build_items_response=build_items_response,
            utc_now=utc_now,
        )

    async def items(
        self,
        *,
        request: Request,
        limit: int = 50,
        offset: int = 0,
        cursor: str = "",
        q: str = "",
        source: str = "",
        section: str = "",
        status: str = "",
        range: str = "all",
        sort: str = "newest",
    ) -> dict[str, Any]:
        try:
            query = self.context.parse_items_query(
                limit=limit,
                offset=offset,
                cursor=cursor,
                q=q,
                source=source,
                section=section,
                status=status,
                range=range,
                sort=sort,
            )
        except self.context.items_query_error_cls as e:
            field = getattr(e, "field", "query")
            value = getattr(e, "value", None)
            return self.context.resp_err("INVALID_PARAM", str(e), details={field: value})

        pool = await self.context.get_pool(request)
        has_tasks = await self.context.delivery_tasks_table_exists(pool)
        t0 = self.context.utc_now()
        page = await self.context.query_items_page(pool, query=query, has_tasks=has_tasks)
        page["rows"] = [self.context.map_item_row(row) for row in page["rows"]]
        dt_ms = int((self.context.utc_now() - t0).total_seconds() * 1000)
        biz.info(
            "ℹ️ 爬虫文章列表：查询完成。",
            range=query["range"],
            q=bool(query["q"]),
            source=query["source"],
            section=query["section"],
            status=query["status"],
            cursor=bool(query["cursor"]),
            rows=len(page["rows"] or []),
            duration_ms=dt_ms,
        )
        return self.context.build_items_response(page, query=query)


def build_crawler_query_service(
    *,
    get_pool: GetPoolFn,
    resp_err: RespErrFn,
    delivery_tasks_table_exists: DeliveryTasksTableExistsFn,
    parse_items_query: ParseItemsQueryFn,
    items_query_error_cls: type[Exception],
    query_items_page: QueryItemsPageFn,
    map_item_row: MapItemRowFn,
    build_items_response: BuildItemsResponseFn,
    utc_now: UtcNowFn,
) -> CrawlerQueryService:
    return CrawlerQueryService(
        get_pool=get_pool,
        resp_err=resp_err,
        delivery_tasks_table_exists=delivery_tasks_table_exists,
        parse_items_query=parse_items_query,
        items_query_error_cls=items_query_error_cls,
        query_items_page=query_items_page,
        map_item_row=map_item_row,
        build_items_response=build_items_response,
        utc_now=utc_now,
    )
