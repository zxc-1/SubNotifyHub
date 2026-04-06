from __future__ import annotations

from typing import Any

from services.crawler.config_service import CrawlerConfigService

# Step 5 decision: config_handlers 保留为薄适配层；配置 owner 逻辑继续下沉到
# CrawlerConfigService，不再让 usecases 回流 function bag 或内联配置拼装。


def _resolve_config_service(
    *,
    config_service: CrawlerConfigService | None = None,
    service: CrawlerConfigService | None = None,
) -> CrawlerConfigService:
    resolved = config_service or service
    if resolved is None:
        raise TypeError("config_service or service is required")
    return resolved


async def config_get(
    *,
    config_service: CrawlerConfigService | None = None,
    service: CrawlerConfigService | None = None,
    **_unused: Any,
) -> dict[str, Any]:
    return await _resolve_config_service(
        config_service=config_service,
        service=service,
    ).config_get()


async def config_update(
    *,
    patch: dict[str, Any],
    config_service: CrawlerConfigService | None = None,
    service: CrawlerConfigService | None = None,
    **_unused: Any,
) -> dict[str, Any]:
    return await _resolve_config_service(
        config_service=config_service,
        service=service,
    ).config_update(patch)
