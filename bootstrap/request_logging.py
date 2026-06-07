"""Request logging + metrics middleware.

Keep middleware construction out of bootstrap_app_factory to reduce noise and
make it easier to reuse in alternate entrypoints.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Request

from core.logging import get_biz_logger, get_biz_logger_adapter, is_user_path, set_kind, set_request, set_trace_id
from core.metrics import metrics
from core.runtime_ctx import bind_ctx, reset_ctx
from core.suppress import suppress
from settings.runtime import bind_settings, reset_settings

logger = get_biz_logger_adapter(__name__)
biz = get_biz_logger(__name__)


def _set_request_trace_id(request: Request, trace_id: str) -> None:
    try:
        request.state.trace_id = trace_id
    except (AttributeError, RuntimeError) as e:
        logger.warn_once(f"⚠️ 非关键异常已忽略：请求 trace_id 设置失败（已忽略） - trace_id={trace_id}, 原因={type(e).__name__}。")


def _bind_request_settings(request: Request, trace_id: str):
    try:
        return bind_settings(getattr(request.app.state, "settings", None))
    except (AttributeError, TypeError, RuntimeError) as e:
        logger.warn_once(f"⚠️ 非关键异常已忽略：请求设置绑定失败（已忽略） - trace_id={trace_id}, 原因={type(e).__name__}。")
        return None


def _bind_request_ctx(request: Request, trace_id: str):
    try:
        return bind_ctx(getattr(request.app.state, "ctx", None))
    except (AttributeError, TypeError, RuntimeError) as e:
        logger.warn_once(f"⚠️ 非关键异常已忽略：请求上下文绑定失败（已忽略） - trace_id={trace_id}, 原因={type(e).__name__}。")
        return None


def _route_template(request: Request) -> str:
    try:
        route = request.scope.get("route")
        return str(getattr(route, "path", None) or request.url.path)
    except Exception:
        return request.url.path


def _duration_ms(start_perf: float) -> int:
    return int((time.perf_counter() - start_perf) * 1000)


def _metrics_labels(request: Request, route_tmpl: str, status: int | str) -> dict[str, str]:
    return {"method": request.method, "path": route_tmpl, "status": str(status)}


def _record_http_metrics(request: Request, route_tmpl: str, status: int | str, dur_ms: int, *, site: str) -> None:
    try:
        labels = _metrics_labels(request, route_tmpl, status)
        metrics.inc("http_requests", labels=labels)
        metrics.observe("http_request_duration_ms", float(dur_ms), labels=labels)
    except Exception as e:
        suppress(site=site, exc=e, logger=logger, fallback=None)


def _record_http_metrics_warn_once(request: Request, route_tmpl: str, status: int | str, dur_ms: int) -> None:
    try:
        labels = _metrics_labels(request, route_tmpl, status)
        metrics.inc("http_requests", labels=labels)
        metrics.observe("http_request_duration_ms", float(dur_ms), labels=labels)
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(f"⚠️ 非关键异常已忽略：HTTP 请求指标记录失败（已忽略） - 路径={route_tmpl}, 原因={type(e).__name__}。")


def _set_trace_header(response: Any, trace_id: str, *, site: str | None = None) -> None:
    try:
        response.headers["X-Trace-Id"] = trace_id
    except Exception as e:
        if site:
            suppress(site=site, exc=e, logger=logger, fallback=None)
        else:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：HTTP 响应头设置失败（已忽略） - trace_id={trace_id}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )


def _set_group_result(status: Any, dur_ms: int, route_tmpl: str) -> None:
    try:
        status_int = int(status)
    except Exception:
        status_int = 500
    if status_int >= 500:
        biz.set_result("fail", "HTTP 响应", status=status_int, duration_ms=dur_ms, path=route_tmpl)
    elif status_int >= 400:
        biz.set_result("warn", "HTTP 响应", status=status_int, duration_ms=dur_ms, path=route_tmpl)
    else:
        biz.set_result("ok", "HTTP 响应", status=status_int, duration_ms=dur_ms, path=route_tmpl)


async def _run_user_request(request: Request, call_next, *, trace_id: str, route_tmpl: str, start_perf: float):
    group = biz.entry(
        domain="HTTP接口",
        action=str(request.method or "").upper(),
        group_title=f"HTTP {request.method} {route_tmpl}",
        method=request.method,
        path=route_tmpl,
        trace_id=trace_id,
    )
    with group:
        response = await call_next(request)
        dur_ms = _duration_ms(start_perf)
        status = getattr(response, "status_code", 500)
        _record_http_metrics(request, route_tmpl, status, dur_ms, site="bootstrap/request_logging:metrics_user")
        _set_trace_header(response, trace_id, site="bootstrap/request_logging:set_trace_header_user")
        _set_group_result(status, dur_ms, route_tmpl)
        return response


async def _run_non_user_request(request: Request, call_next, *, trace_id: str, route_tmpl: str, start_perf: float):
    response = await call_next(request)
    dur_ms = _duration_ms(start_perf)
    status = getattr(response, "status_code", 500)
    _record_http_metrics_warn_once(request, route_tmpl, status, dur_ms)
    _set_trace_header(response, trace_id)
    return response


def _log_request_crash(request: Request, route_tmpl: str, start_perf: float) -> None:
    dur_ms = _duration_ms(start_perf)
    _record_http_metrics(request, route_tmpl, "500", dur_ms, site="bootstrap/request_logging:metrics_on_crash")
    logger.fail(
        "❌ 请求处理崩溃（已记录异常）：详情见字段。",
        path=request.url.path,
        dur_ms=dur_ms,
        exc_info=True,
    )


def _reset_request_tokens(tok_s, tok_c) -> None:
    if tok_c is not None:
        reset_ctx(tok_c)
    if tok_s is not None:
        reset_settings(tok_s)


async def _request_logger_impl(request: Request, call_next):
    datetime.now(timezone.utc)
    start_perf = time.perf_counter()
    kind = "user" if is_user_path(request.url.path) else ""
    trace_id = request.headers.get("X-Trace-Id") or uuid.uuid4().hex[:12]
    _set_request_trace_id(request, trace_id)
    tok_s = _bind_request_settings(request, trace_id)
    tok_c = _bind_request_ctx(request, trace_id)

    try:
        route_tmpl = _route_template(request)
        with set_trace_id(trace_id), set_kind(kind), set_request(request.method, request.url.path):
            if kind == "user":
                return await _run_user_request(request, call_next, trace_id=trace_id, route_tmpl=route_tmpl, start_perf=start_perf)
            return await _run_non_user_request(request, call_next, trace_id=trace_id, route_tmpl=route_tmpl, start_perf=start_perf)
    except Exception:
        _log_request_crash(request, _route_template(request), start_perf)
        raise
    finally:
        _reset_request_tokens(tok_s, tok_c)


def add_request_logging_middleware(*, app: FastAPI) -> None:
    @app.middleware("http")
    async def _request_logger(request: Request, call_next):
        return await _request_logger_impl(request, call_next)
