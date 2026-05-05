# -*- coding: utf-8 -*-
"""Dedup API 全局异常兜底 (Batch 8 / M1).

## 背景

历史上 16 个 dedup api 文件每个 handler 都重复以下模板:

    @router.get(...)
    async def handler(...):
        ...
        try:
            ...
            return _success_response(...)
        except Exception as e:
            logger.fail(f"... 失败: {e}。", exc_info=True)
            return JSONResponse(
                status_code=500,
                content=_error_response("dedup.<mod>.<reason>_failed", str(e)),
            )

这个模板有 50+ 处复制粘贴, 是 admin_dedup review 中 M1 的根因。

## 设计

`DedupAPIRoute` 继承自 `fastapi.routing.APIRoute`, 在 `get_route_handler`
里把每个 handler 用 try/except 包一层。任何未处理异常都被转成
`dedup.<module>.unhandled` 的 500 envelope, 复用 `_error_response`。

特别注意:
- ``HTTPException`` 直接 re-raise, 让 FastAPI / Starlette 渲染 401/403/404 等
  既有响应（绕过 dedup envelope, 与全局 ``http_errors`` 注册器协作）。
- ``RequestValidationError`` 同理直接 re-raise, 由 FastAPI 422 处理。
- 走流式响应 (SSE / StreamingResponse) 的 handler, 这里只能捕获到 *构造* 阶段
  的异常, 流内异常仍由 generator 自己处理 — 这是 FastAPI 路由层包装的固有
  边界, 不是缺陷。

## 错误码命名

错误码从 `route.endpoint.__module__` 推导出最后一段, 例如:

- ``services.dedup.api.scan`` -> ``dedup.scan.unhandled``
- ``services.dedup.api.monitor`` -> ``dedup.monitor.unhandled``

旧的细分错误码 (例如 ``dedup.scan.start_failed``) 只在 *unhandled* 路径出现,
没有测试或前端依赖具体名称, 重命名安全。所有 *显式业务错误* (例如
``dedup.clean.all_skipped``, ``dedup.operations.not_found``) 仍由 handler
自己 ``return JSONResponse(...)`` 决定, 与本兜底无关。

## 不在本模块做的事

- 不替代 ``bootstrap/http_errors.py`` 的全局 ``@app.exception_handler(Exception)``,
  那个 handler 兜底的是 *非* dedup 路由的异常, 用 SubNotifyHub 全局 envelope。
- 不改 handler 签名, 也不改 ``response_class``, 因此不会触发 FastAPI
  introspection 重新解析类型注解 (历史 Batch 3 撤回 M1 的根因)。
"""

from __future__ import annotations

from collections.abc import Coroutine
from typing import Any, Callable

from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from .base import _error_response, logger


def _derive_error_code(endpoint: Any) -> str:
    """从 endpoint 的模块名推导错误码。

    例:
        services.dedup.api.scan.start_scan -> dedup.scan.unhandled
        services.dedup.api.monitor.merge_versions -> dedup.monitor.unhandled
    """
    module = getattr(endpoint, "__module__", "") or ""
    parts = [seg for seg in module.split(".") if seg]
    suffix = parts[-1] if parts else "unknown"
    return f"dedup.{suffix}.unhandled"


class DedupAPIRoute(APIRoute):
    """APIRoute 子类, 在 handler 外层兜底未处理异常。

    用法:
        route.__class__ = DedupAPIRoute
        route.app = request_response(route.get_route_handler())

    FastAPI ``include_router`` 会保留已合入子路由的原 class, 父 router 的
    ``route_class`` 不会自动传播到这些路由。dedup 的总 router 因此在
    ``services.dedup.api._build_router`` 合并完成后手动改挂每条 ``APIRoute``,
    并重建 ``route.app`` 让本类的 ``get_route_handler`` 真正生效。
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original_handler = super().get_route_handler()
        endpoint = self.endpoint
        error_code = _derive_error_code(endpoint)
        endpoint_name = getattr(endpoint, "__name__", "unknown")

        async def wrapped_route_handler(request: Request) -> Response:
            try:
                return await original_handler(request)
            except (HTTPException, RequestValidationError):
                # FastAPI/Starlette 已注册的处理器负责渲染 (401/403/404/422 等)
                raise
            except Exception as exc:
                logger.fail(
                    f"❌ dedup api 未处理异常 - endpoint={endpoint_name} 错误={type(exc).__name__}: {exc}。"
                    "建议: 查看错误堆栈与 trace_id, 修复 handler 内的根因后重试。",
                    exc_info=True,
                )
                return JSONResponse(
                    status_code=500,
                    content=_error_response(error_code, str(exc)),
                )

        return wrapped_route_handler


__all__ = ["DedupAPIRoute"]
