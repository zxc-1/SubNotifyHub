from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from fastapi import Request

from services.crawler import query_service as crawler_query_service
from services.crawler.handler_context import CrawlerHandlerContext
from services.crawler.query_service import CrawlerQueryService
from services.crawler.run_handlers import CrawlerRunService


@dataclass(slots=True)
class CrawlerAdminServiceFactory:
    request: Request
    get_pool: Callable[..., Any]
    resp_ok: Callable[..., dict[str, Any]]
    resp_err: Callable[..., dict[str, Any]]
    delivery_tasks_table_exists: Callable[[Any], Any]
    parse_item_id: Callable[[Any], int]
    utc_now: Callable[[], Any]
    logger: Any

    def handler_context(self) -> CrawlerHandlerContext:
        return CrawlerHandlerContext(
            request=self.request,
            get_pool=self.get_pool,
            resp_ok=self.resp_ok,
            resp_err=self.resp_err,
        )

    def query_service(self) -> CrawlerQueryService:
        return crawler_query_service.build_crawler_query_service(
            request=self.request,
            get_pool=self.get_pool,
            resp_ok=self.resp_ok,
            resp_err=self.resp_err,
            delivery_tasks_table_exists=self.delivery_tasks_table_exists,
            parse_item_id=self.parse_item_id,
            utc_now=self.utc_now,
            logger=self.logger,
        )

    def run_service(self) -> CrawlerRunService:
        return CrawlerRunService(
            context=self.handler_context(),
        )
