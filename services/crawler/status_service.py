from __future__ import annotations

from dataclasses import dataclass
from inspect import isawaitable
from typing import Any, Awaitable, Protocol

from fastapi import Request

from core.env_utils import env_str

MaybeStatusDict = dict[str, Any] | Awaitable[dict[str, Any]]


class LoadCrawlerConfigSnapshotFn(Protocol):
    def __call__(self) -> MaybeStatusDict: ...


class QueryDbHealthFn(Protocol):
    def __call__(self, config_snapshot: dict[str, Any]) -> MaybeStatusDict: ...


class GetPoolFn(Protocol):
    async def __call__(self, request: Request) -> Any: ...


class LoadWebAccessReportFn(Protocol):
    def __call__(self, request: Request) -> dict[str, Any]: ...


class QueryCd2HealthFn(Protocol):
    def __call__(self, config_snapshot: dict[str, Any], *, db_health: dict[str, Any]) -> MaybeStatusDict: ...


class QueryCircuitStatusFn(Protocol):
    def __call__(self) -> MaybeStatusDict: ...


class QuerySubscriptionStatusFn(Protocol):
    def __call__(self, pool: Any, *, cron_expr: str) -> MaybeStatusDict: ...


class QueryQueueStatusFn(Protocol):
    def __call__(self, pool: Any) -> MaybeStatusDict: ...


class BuildStatusResponseFn(Protocol):
    def __call__(
        self,
        *,
        config_snapshot: dict[str, Any],
        db_health: dict[str, Any],
        cd2_health: dict[str, Any],
        circuit_status: dict[str, Any],
        web_access_report: dict[str, Any],
        subscription_status: dict[str, Any],
        queue_status: dict[str, Any],
    ) -> dict[str, Any]: ...


@dataclass(frozen=True)
class CrawlerStatusServiceContext:
    load_crawler_config_snapshot: LoadCrawlerConfigSnapshotFn
    query_db_health: QueryDbHealthFn
    get_pool: GetPoolFn
    load_web_access_report: LoadWebAccessReportFn
    query_cd2_health: QueryCd2HealthFn
    query_circuit_status: QueryCircuitStatusFn
    query_subscription_status: QuerySubscriptionStatusFn
    query_queue_status: QueryQueueStatusFn
    build_status_response: BuildStatusResponseFn


async def _maybe_await(value: MaybeStatusDict) -> dict[str, Any]:
    return await value if isawaitable(value) else value


class CrawlerStatusService:
    """聚合 crawler status 读侧查询，收口 usecase 编排边界。"""

    def __init__(
        self,
        *,
        load_crawler_config_snapshot: LoadCrawlerConfigSnapshotFn,
        query_db_health: QueryDbHealthFn,
        get_pool: GetPoolFn,
        load_web_access_report: LoadWebAccessReportFn,
        query_cd2_health: QueryCd2HealthFn,
        query_circuit_status: QueryCircuitStatusFn,
        query_subscription_status: QuerySubscriptionStatusFn,
        query_queue_status: QueryQueueStatusFn,
        build_status_response: BuildStatusResponseFn,
    ) -> None:
        self.context = CrawlerStatusServiceContext(
            load_crawler_config_snapshot=load_crawler_config_snapshot,
            query_db_health=query_db_health,
            get_pool=get_pool,
            load_web_access_report=load_web_access_report,
            query_cd2_health=query_cd2_health,
            query_circuit_status=query_circuit_status,
            query_subscription_status=query_subscription_status,
            query_queue_status=query_queue_status,
            build_status_response=build_status_response,
        )

    async def status(self, *, request: Request) -> dict[str, Any]:
        config_snapshot = await _maybe_await(self.context.load_crawler_config_snapshot())
        db_health = await _maybe_await(self.context.query_db_health(config_snapshot))
        pool = getattr(request.app.state, "crawler_db_pool", None)
        if pool is None and bool(db_health.get("ok")):
            try:
                pool = await self.context.get_pool(request)
            except Exception:
                pool = None

        cron_expr = str(config_snapshot.get("cron_expr") or env_str("CRAWLER_SUBS_CRON", "*/2 * * * *").strip() or "*/2 * * * *")
        web_access_report = self.context.load_web_access_report(request)
        cd2_health = await _maybe_await(self.context.query_cd2_health(config_snapshot, db_health=db_health))
        circuit_status = await _maybe_await(self.context.query_circuit_status())
        subscription_status = await _maybe_await(self.context.query_subscription_status(pool, cron_expr=cron_expr))
        queue_status = await _maybe_await(self.context.query_queue_status(pool))
        return self.context.build_status_response(
            config_snapshot=config_snapshot,
            db_health=db_health,
            cd2_health=cd2_health,
            circuit_status=circuit_status,
            web_access_report=web_access_report,
            subscription_status=subscription_status,
            queue_status=queue_status,
        )
