from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from services.crawler.config_service import CrawlerConfigService
from services.crawler.handler_context import CrawlerConfigHandlerContext, CrawlerHandlerContext


@dataclass(slots=True)
class CrawlerRouteDeps:
    context: CrawlerHandlerContext

    def as_kwargs(self) -> dict[str, Any]:
        return {
            "context": self.context,
            "request": self.context.request,
            "get_pool": self.context.get_pool,
            "resp_ok": self.context.resp_ok,
            "resp_err": self.context.resp_err,
        }


@dataclass(slots=True)
class CrawlerDeliveryHandlerDeps:
    route: CrawlerRouteDeps
    delivery_tasks_table_exists: Callable[[Any], Any]
    parse_item_id: Callable[[Any], int]

    def as_kwargs(self) -> dict[str, Any]:
        return {
            **self.route.as_kwargs(),
            "delivery_tasks_table_exists": self.delivery_tasks_table_exists,
            "parse_item_id": self.parse_item_id,
        }


@dataclass(slots=True)
class CrawlerHomeHandlerDeps:
    route: CrawlerRouteDeps
    now_ts: Callable[[], float]
    home_cache: dict[str, tuple[float, dict[str, Any]]]
    home_cache_ttl_s: float
    utc_now: Callable[[], Any]

    def as_kwargs(self) -> dict[str, Any]:
        return {
            **self.route.as_kwargs(),
            "now_ts": self.now_ts,
            "home_cache": self.home_cache,
            "home_cache_ttl_s": self.home_cache_ttl_s,
            "utc_now": self.utc_now,
        }


@dataclass(slots=True)
class CrawlerConfigHandlerDeps:
    context: CrawlerConfigHandlerContext
    service: CrawlerConfigService

    @property
    def config_service(self) -> CrawlerConfigService:
        return self.service

    def as_kwargs(self) -> dict[str, Any]:
        return {
            "context": self.context,
            "service": self.service,
            "config_service": self.config_service,
        }


@dataclass(slots=True)
class CrawlerQueryHandlerDeps:
    request: Any
    service: Any

    @property
    def query_service(self) -> Any:
        return self.service

    def as_kwargs(self) -> dict[str, Any]:
        return {
            "request": self.request,
            "service": self.service,
            "query_service": self.query_service,
        }


@dataclass(slots=True)
class CrawlerRunQueryHandlerDeps:
    request: Any
    get_pool: Callable[..., Any]
    resp_ok: Callable[..., dict[str, Any]]

    def as_kwargs(self) -> dict[str, Any]:
        return {
            "request": self.request,
            "get_pool": self.get_pool,
            "resp_ok": self.resp_ok,
        }
