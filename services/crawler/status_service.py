from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from fastapi import HTTPException

from services.crawler.handler_context import CrawlerHandlerContext, ensure_response_envelope


@dataclass(slots=True)
class CrawlerStatusService:
    context: CrawlerHandlerContext
    maybe_await: Callable[[Any], Any]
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

    async def status(self) -> dict[str, Any]:
        request = self.context.request
        config_snapshot = await self.maybe_await(self.load_crawler_config_snapshot())
        db_health = await self.maybe_await(self.query_db_health(config_snapshot))
        pool = getattr(request.app.state, "crawler_db_pool", None)
        if pool is None and bool(db_health.get("ok")):
            try:
                pool = await self.maybe_await(self.context.get_pool(request))
            except HTTPException as exc:
                self.logger.warn(
                    "crawler status 已降级：连接池未就绪，已回退为无池状态，状态查询将继续返回结果。无需操作。",
                    status_code=exc.status_code,
                    detail=getattr(exc, "detail", None),
                )
                pool = None

        cron_expr = str(config_snapshot.get("cron_expr") or self.fallback_cron_expr()).strip() or "*/2 * * * *"
        web_access_report = await self.maybe_await(self.load_web_access_report(request))
        cd2_health = await self.maybe_await(self.query_cd2_health(config_snapshot, db_health=db_health))
        circuit_status = await self.maybe_await(self.query_circuit_status())
        subscription_status = await self.maybe_await(self.query_subscription_status(pool, cron_expr=cron_expr))
        queue_status = await self.maybe_await(self.query_queue_status(pool))
        payload = await self.maybe_await(
            self.build_status_response(
                config_snapshot=config_snapshot,
                db_health=db_health,
                cd2_health=cd2_health,
                circuit_status=circuit_status,
                web_access_report=web_access_report,
                subscription_status=subscription_status,
                queue_status=queue_status,
            )
        )
        return ensure_response_envelope(payload, resp_ok=self.context.resp_ok)
