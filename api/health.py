from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from api.responses import success_response
from core.context import AppContext
from core.data_paths import data_fallback_health_warnings
from core.logging import get_biz_logger_adapter
from core.metrics import metrics
from core.roles import get_app_role
from core.runtime_delivery_contract import ProbeResult, evaluate_runtime_delivery_contract
from forward_bridge.config import get_forward_bridge_enabled
from notifier.worker import NotificationWorker
from ports.settings_provider import get_settings
from settings.runtime import get_settings_load_errors, in_safe_mode

logger = get_biz_logger_adapter(__name__)

router = APIRouter()


def _count_recent(dq: deque, *, cutoff: float) -> int:
    try:
        while dq and float(dq[0]) < cutoff:
            dq.popleft()
        return len(dq)
    except (ValueError, TypeError, IndexError) as e:
        logger.detail(f"最近计数统计失败 - 原因={type(e).__name__}")
        return 0


def _build_health_runtime_data(request: Request) -> dict[str, Any]:
    s = get_settings()
    worker: Optional[NotificationWorker] = getattr(request.app.state, "notifier_worker", None)
    ctx: Optional[AppContext] = getattr(request.app.state, "ctx", None)

    now_ts = datetime.now(timezone.utc).timestamp()
    cutoff = now_ts - 600

    notify_dq = getattr(ctx, "recent_notify_times", None) if ctx is not None else getattr(request.app.state, "_recent_notify_times", deque(maxlen=2000))
    attempt_dq = (
        getattr(ctx, "recent_notify_attempt_times", None) if ctx is not None else getattr(request.app.state, "_recent_notify_attempt_times", deque(maxlen=2000))
    )
    webhook_dq = getattr(ctx, "recent_webhook_times", None) if ctx is not None else getattr(request.app.state, "_recent_webhook_times", deque(maxlen=2000))

    recent_notify_10m = _count_recent(notify_dq or deque(maxlen=2000), cutoff=cutoff)
    recent_attempt_10m = _count_recent(attempt_dq or deque(maxlen=2000), cutoff=cutoff)
    recent_webhook_10m = _count_recent(webhook_dq or deque(maxlen=2000), cutoff=cutoff)
    warnings = list(getattr(request.app.state, "health_warnings", []) or [])
    try:
        warnings.extend(f"config_error: {item}" for item in get_settings_load_errors() or [])
        if in_safe_mode():
            warnings.append("safe_mode: rescue_mode_enabled")
        warnings.extend(data_fallback_health_warnings())
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：合并 settings 错误信息到 /health 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )

    return {
        "version": s.APP_VERSION,
        "worker": {
            "running": bool(worker and worker.running_workers > 0),
            "queue_size": worker.queue_size if worker else 0,
            "max_queue_size": worker.max_queue_size if worker else s.NOTIFIER_MAX_QUEUE_SIZE,
            "concurrency": s.NOTIFIER_WORKER_CONCURRENCY,
            "recent_10m": recent_notify_10m,
            "sent_10m": recent_notify_10m,
            "attempt_10m": recent_attempt_10m,
            "recent_attempt_10m": recent_attempt_10m,
            "recent_notify_10m": recent_notify_10m,
            "recent_webhook_10m": recent_webhook_10m,
        },
        "webhook": {"recent_10m": recent_webhook_10m},
        "forward": {"enabled": bool(get_forward_bridge_enabled())},
        "telegram": {"dry_run": s.NOTIFIER_DRY_RUN},
        "admin": {"credentials_ready": bool(getattr(request.app.state, "admin_credentials_ready", True))},
        "preflight": getattr(request.app.state, "preflight", None),
        "warnings": warnings,
        "metrics": metrics.snapshot(),
    }


def _to_probe_response(result: ProbeResult) -> JSONResponse:
    return success_response(data=result.data, status_code=result.status_code)


def _evaluate_formal_probe_contract(request: Request):
    if get_app_role() != "all":
        raise HTTPException(status_code=404)
    return evaluate_runtime_delivery_contract(request.app)


@router.get("/livez")
async def livez(request: Request) -> JSONResponse:
    logger.detail("收到 liveness 探针请求")
    contract = _evaluate_formal_probe_contract(request)
    return _to_probe_response(contract.livez)


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    logger.detail("收到 readiness 探针请求")
    contract = _evaluate_formal_probe_contract(request)
    return _to_probe_response(contract.readyz)


@router.get("/startupz")
async def startupz(request: Request) -> JSONResponse:
    logger.detail("收到 startup 探针请求")
    contract = _evaluate_formal_probe_contract(request)
    return _to_probe_response(contract.startupz)


@router.get("/health")
async def health(request: Request) -> JSONResponse:
    """共享 runtime contract 的兼容健康检查。"""
    logger.detail("收到健康检查请求")
    contract = evaluate_runtime_delivery_contract(request.app)
    ready = contract.readyz
    payload = dict(ready.data)
    payload["degraded"] = payload.get("status") == "degraded"
    payload.update(_build_health_runtime_data(request))
    return success_response(data=payload, status_code=ready.status_code)
