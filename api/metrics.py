from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from api.responses import success_response
from core.db.pool_manager import get_all_pool_stats
from core.exceptions import get_exception_counts, get_exception_summary
from core.logging import get_biz_logger
from core.metrics import metrics
from core.webhook_security import get_remote_ip, secret_matches
from ports.settings_provider import get_settings

biz = get_biz_logger(__name__)


def _require_metrics_token(request: Request) -> None:
    """只认 Authorization: Bearer <METRICS_TOKEN>；没配置 token 时默认关闭。

    只取 Request，不声明 Header 参数，OpenAPI（前端类型的来源）保持不变。
    """
    expected = str(getattr(get_settings(), "METRICS_TOKEN", None) or "").strip()
    if not expected:
        biz.warn_once(
            "⚠️ /metrics 请求已拒绝：未配置 METRICS_TOKEN，指标接口默认关闭，返回 403。"
            "建议：需要 Prometheus 采集时在 .env 设置 METRICS_TOKEN，并在采集配置的 authorization.credentials 填同一个值。",
            key="api.metrics:token_not_configured",
            来源IP=get_remote_ip(request),
        )
        raise HTTPException(status_code=403, detail="metrics disabled: METRICS_TOKEN is not set")
    scheme, _, credentials = (request.headers.get("Authorization") or "").strip().partition(" ")
    if scheme.lower() != "bearer" or not secret_matches(credentials.strip(), expected):
        biz.warn(
            "⚠️ /metrics 请求已拒绝：缺少或错误的 Bearer token，返回 401。建议：核对采集端 authorization.credentials 与 METRICS_TOKEN 是否一致。",
            来源IP=get_remote_ip(request),
            reason="metrics_token_mismatch",
        )
        raise HTTPException(status_code=401, detail="invalid or missing metrics token", headers={"WWW-Authenticate": "Bearer"})


router = APIRouter(dependencies=[Depends(_require_metrics_token)])


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics_endpoint() -> PlainTextResponse:
    """Prometheus 格式指标端点，保持原格式不变。"""
    text = metrics.export_prometheus()
    return PlainTextResponse(content=text, media_type="text/plain; version=0.0.4; charset=utf-8")


@router.get("/metrics/exceptions", response_class=JSONResponse)
async def exception_metrics_endpoint() -> JSONResponse:
    """获取异常指标摘要。

    Returns:
        包含异常计数和摘要信息的 JSON 响应

    Requirements: 6.2
    """
    return success_response(data=get_exception_summary())


@router.get("/metrics/exceptions/counts", response_class=JSONResponse)
async def exception_counts_endpoint() -> JSONResponse:
    """获取异常计数详情。

    Returns:
        嵌套字典，结构为 {category: {module: count}}

    Requirements: 6.2
    """
    return success_response(data=get_exception_counts())


@router.get("/metrics/db-pools", response_class=JSONResponse)
async def db_pool_metrics_endpoint() -> JSONResponse:
    """获取数据库连接池指标。

    Returns:
        包含所有连接池统计信息的 JSON 响应，包括：
        - sync_pools: 同步连接池统计
        - async_pools: 异步连接池统计
        - summary: 汇总信息（总池数、总活跃连接、总空闲连接）

    Requirements: 7.2
    """
    return success_response(data=get_all_pool_stats())
