from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from services.crawler.config_service import CrawlerConfigService
from services.crawler.delivery_handlers import CrawlerDeliveryService
from services.crawler.handler_context import CrawlerHandlerContext
from services.crawler.plan_service import CrawlerPlanService
from services.crawler.query_service import CrawlerQueryService
from services.crawler.run_handlers import CrawlerRunService
from services.crawler.status_service import CrawlerStatusService
from services.crawler.subscription_handlers import CrawlerSubscriptionService


@dataclass(slots=True)
class CrawlerRuntimeBootstrap:
    request: Any
    get_pool: Callable[[Any], Any]
    resp_ok: Callable[..., dict[str, Any]]
    resp_err: Callable[..., dict[str, Any]]
    maybe_await: Callable[[Any], Any]
    read_overrides: Callable[[], dict[str, Any]]
    write_overrides: Callable[[dict[str, Any]], None]
    deep_merge: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
    sanitize_ui_config_tree: Callable[[dict[str, Any]], dict[str, Any]]
    load_ui_config: Callable[[], dict[str, Any]]
    default_config_from_env: Callable[[], dict[str, Any]]
    load_crawler_config_snapshot: Callable[[], Any]
    query_db_health: Callable[[dict[str, Any]], Any]
    load_web_access_report: Callable[[Any], Any]
    query_cd2_health: Callable[..., Any]
    query_circuit_status: Callable[[], Any]
    query_subscription_status: Callable[..., Any]
    query_queue_status: Callable[[Any], Any]
    build_status_response: Callable[..., dict[str, Any]]
    fallback_cron_expr: Callable[[], str]
    logger: Any
    parse_item_id: Callable[[Any], int]
    delivery_tasks_table_exists: Callable[[Any], Any]
    parse_items_query: Callable[..., dict[str, Any]]
    items_query_error_cls: type[Exception]
    query_items_page: Callable[..., Any]
    map_item_row: Callable[[dict[str, Any]], dict[str, Any]]
    build_items_response: Callable[..., dict[str, Any]]
    utc_now: Any

    def handler_context(self) -> CrawlerHandlerContext:
        return CrawlerHandlerContext(
            request=self.request,
            get_pool=self.get_pool,
            resp_ok=self.resp_ok,
            resp_err=self.resp_err,
        )

    def config_service(self) -> CrawlerConfigService:
        return CrawlerConfigService(
            read_overrides=self.read_overrides,
            write_overrides=self.write_overrides,
            deep_merge=self.deep_merge,
            sanitize_ui_config_tree=self.sanitize_ui_config_tree,
            load_ui_config=self.load_ui_config,
            default_config_from_env=self.default_config_from_env,
            resp_ok=self.resp_ok,
        )

    def status_service(self) -> CrawlerStatusService:
        return CrawlerStatusService(
            context=self.handler_context(),
            maybe_await=self.maybe_await,
            load_crawler_config_snapshot=self.load_crawler_config_snapshot,
            query_db_health=self.query_db_health,
            load_web_access_report=self.load_web_access_report,
            query_cd2_health=self.query_cd2_health,
            query_circuit_status=self.query_circuit_status,
            query_subscription_status=self.query_subscription_status,
            query_queue_status=self.query_queue_status,
            build_status_response=self.build_status_response,
            fallback_cron_expr=self.fallback_cron_expr,
            logger=self.logger,
        )

    def query_service(self) -> CrawlerQueryService:
        return CrawlerQueryService(
            context=self.handler_context(),
            parse_item_id=self.parse_item_id,
            delivery_tasks_table_exists=self.delivery_tasks_table_exists,
            parse_items_query=self.parse_items_query,
            items_query_error_cls=self.items_query_error_cls,
            query_items_page=self.query_items_page,
            map_item_row=self.map_item_row,
            build_items_response=self.build_items_response,
            utc_now=self.utc_now,
            logger=self.logger,
        )

    def plan_service(self) -> CrawlerPlanService:
        return CrawlerPlanService(
            context=self.handler_context(),
            read_overrides=self.read_overrides,
            write_overrides=self.write_overrides,
            deep_merge=self.deep_merge,
        )

    def subscription_service(self) -> CrawlerSubscriptionService:
        return CrawlerSubscriptionService(context=self.handler_context())

    def delivery_service(self) -> CrawlerDeliveryService:
        return CrawlerDeliveryService(
            context=self.handler_context(),
            delivery_tasks_table_exists=self.delivery_tasks_table_exists,
            parse_item_id=self.parse_item_id,
        )

    def run_service(self) -> CrawlerRunService:
        return CrawlerRunService(
            context=self.handler_context(),
            read_overrides=self.read_overrides,
        )
