from __future__ import annotations

from inspect import isawaitable
from typing import Any

from fastapi import HTTPException, Request

from services.crawler import runtime_bootstrap as crawler_runtime_bootstrap


async def get_pool(request: Request):
    bootstrap = crawler_runtime_bootstrap.build_crawler_runtime_bootstrap()
    try:
        return await bootstrap.get_pool(request=request)
    except crawler_runtime_bootstrap.CrawlerRuntimeNotReadyError as e:
        raise HTTPException(status_code=503, detail={"error": "crawler DB pool not ready", "hint": e.hint}) from e


async def maybe_await(value: Any) -> Any:
    return await value if isawaitable(value) else value


__all__ = ["get_pool", "maybe_await"]
