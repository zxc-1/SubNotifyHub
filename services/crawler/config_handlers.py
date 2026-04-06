from __future__ import annotations

from typing import Any

from services.crawler.config_service import CrawlerConfigService
from services.crawler.handler_context import CrawlerConfigHandlerContext


def _resolve_config_service(
    *,
    context: CrawlerConfigHandlerContext | None,
    service: CrawlerConfigService | None,
) -> CrawlerConfigService:
    if service is not None:
        return service
    if context is None:
        raise TypeError("context or service is required")
    return CrawlerConfigService(context=context)


async def config_get(
    *,
    resp_ok: Any,
    context: CrawlerConfigHandlerContext | None = None,
    service: CrawlerConfigService | None = None,
) -> dict[str, Any]:
    cfg_service = _resolve_config_service(
        context=context,
        service=service,
    )
    return resp_ok(cfg_service.get_ui_config())


async def config_update(
    *,
    patch: dict[str, Any],
    resp_ok: Any,
    context: CrawlerConfigHandlerContext | None = None,
    service: CrawlerConfigService | None = None,
) -> dict[str, Any]:
    cfg_service = _resolve_config_service(
        context=context,
        service=service,
    )
    return resp_ok(cfg_service.update_ui_config(patch))
