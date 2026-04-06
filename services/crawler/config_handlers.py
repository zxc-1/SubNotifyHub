from __future__ import annotations

from typing import Any

from services.crawler.config_service import CrawlerConfigService

# Step 5 decision: config_handlers 保留为薄适配层；配置 owner 逻辑继续下沉到
# CrawlerConfigService，不再让 usecases 回流 function bag 或内联配置拼装。


async def config_get(
    *,
    config_service: CrawlerConfigService,
    **_unused: Any,
) -> dict[str, Any]:
    return await config_service.config_get()


async def config_update(
    *,
    config_service: CrawlerConfigService,
    patch: dict[str, Any],
    **_unused: Any,
) -> dict[str, Any]:
    return await config_service.config_update(patch)
