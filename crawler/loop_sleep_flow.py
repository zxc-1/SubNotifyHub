from __future__ import annotations

import asyncio
from typing import Any

from core.bool_flags import parse_bool_flag
from core.suppress import suppress
from crawler.config import load_crawler_config
from crawler.service_runtime import CrawlerLoopRuntime, DeliveryLoopContext, reload_worker_runtime


async def try_reload_worker_runtime(
    ctx: dict[str, Any],
    *,
    poll_interval_ms: int,
    logger: Any,
) -> CrawlerLoopRuntime:
    try:
        cfg = load_crawler_config()
        return reload_worker_runtime(ctx, cfg=cfg, poll_interval_ms=poll_interval_ms)
    except Exception as exc:
        suppress(site="crawler/service:reload_config(worker)", exc=exc, logger=logger, fallback=None)
        return CrawlerLoopRuntime(enabled=False, poll_interval_ms=poll_interval_ms)


async def load_optional_cfg(
    *,
    site: str,
    enabled_attr: str,
    poll_interval_ms: int,
    logger: Any,
    default_enabled: bool,
) -> tuple[Any | None, int, bool]:
    try:
        cfg = load_crawler_config()
        poll_interval_ms = int(cfg.poll_interval_ms)
    except Exception as exc:
        suppress(site=site, exc=exc, logger=logger, fallback=None)
        return None, poll_interval_ms, False
    if not parse_bool_flag(getattr(cfg, "enabled", True), default=True):
        return cfg, poll_interval_ms, False
    return cfg, poll_interval_ms, parse_bool_flag(getattr(cfg, enabled_attr, default_enabled), default=default_enabled)


async def reload_worker_loop_context(
    *,
    loop_ctx: DeliveryLoopContext,
    try_reload_worker_runtime: Any,
) -> CrawlerLoopRuntime:
    runtime = await try_reload_worker_runtime(
        loop_ctx.ctx,
        poll_interval_ms=loop_ctx.poll_interval_ms,
        logger=loop_ctx.logger,
    )
    loop_ctx.runtime = runtime
    loop_ctx.poll_interval_ms = runtime.poll_interval_ms
    return runtime


async def load_optional_cfg_for_context(
    *,
    loop_ctx: DeliveryLoopContext,
    site: str,
    enabled_attr: str,
    default_enabled: bool,
    load_optional_cfg: Any,
    runtime_cls: type[CrawlerLoopRuntime],
) -> tuple[Any | None, bool]:
    cfg, next_poll_interval, enabled = await load_optional_cfg(
        site=site,
        enabled_attr=enabled_attr,
        poll_interval_ms=loop_ctx.poll_interval_ms,
        logger=loop_ctx.logger,
        default_enabled=default_enabled,
    )
    loop_ctx.poll_interval_ms = next_poll_interval
    loop_ctx.runtime = runtime_cls(enabled=enabled, poll_interval_ms=next_poll_interval)
    return cfg, enabled


async def sleep_for_loop(*, loop_ctx: DeliveryLoopContext, minimum_sec: float) -> None:
    await asyncio.sleep(max(minimum_sec, loop_ctx.poll_interval_ms / 1000.0))
