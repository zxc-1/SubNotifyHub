"""HTTP error handling registration.

Centralizes all exception handlers to avoid duplicated registration and schema drift.

JSON response schema (standardized):

    {
      "success": false,
      "data": null,
      "error": {
        "code": "ERROR_CODE",
        "message": "...",
        "details": {...}?
      },
      "timestamp": "...",
      "trace_id": "..."
    }

The trace id is also mirrored to header ``X-Trace-Id``.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.responses import ErrorCodes, error_response
from core.exceptions.base import AppException
from core.exceptions.policy import normalize_runtime_policy_details
from core.exceptions.runtime_template import build_runtime_policy_details
from core.logging import get_biz_logger, is_user_path, set_kind, set_request, set_trace_id
from domain.errors import ConflictError, NotFoundError, ValidationError

biz = get_biz_logger(__name__)


def _get_trace_id(request: Request) -> str:
    try:
        return str(getattr(getattr(request, "state", None), "trace_id", "") or request.headers.get("X-Trace-Id") or "")
    except (AttributeError, TypeError) as e:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：trace_id 读取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return ""


def _build_exception_runtime_policy_details(exc: BaseException, *, trace_id: str, error_code: str) -> dict[str, str]:
    sparse_details = normalize_runtime_policy_details(
        {
            "error_code": str(getattr(exc, "error_code", None) or error_code),
            "error_category": str(getattr(exc, "error_category", None) or getattr(exc, "category", "unknown") or "unknown"),
            "error_class": str(getattr(exc, "error_class", None) or "真故障异常"),
            "handling_semantics": str(getattr(exc, "handling_semantics", None) or "fail-fast"),
            "failure_stage": str(getattr(exc, "failure_stage", None) or "http_boundary"),
            "trace_id": trace_id,
        },
        trace_id=trace_id,
    )
    if sparse_details is not None:
        return sparse_details
    return build_runtime_policy_details(
        error_code=str(getattr(exc, "error_code", None) or error_code),
        error_category=str(getattr(exc, "error_category", None) or getattr(exc, "category", "unknown") or "unknown"),
        error_class=str(getattr(exc, "error_class", None) or "真故障异常"),
        handling_semantics=str(getattr(exc, "handling_semantics", None) or "fail-fast"),
        failure_stage=str(getattr(exc, "failure_stage", None) or "http_boundary"),
        trace_id=trace_id,
    )


def _should_serve_spa_for_404(*, path: str, accept: str) -> bool:
    """Check if a 404 should serve SPA HTML (history-mode fallback).

    Returns True when:
    - Client accepts HTML
    - Path is not an API endpoint or static asset
    """
    if "text/html" not in accept:
        return False
    # Exclude API endpoints and static assets
    excluded_prefixes = ("/api/", "/admin/api/", "/static/", "/assets/", "/templates/", "/poster_cache/", "/forward/")
    return not any(path.startswith(prefix) for prefix in excluded_prefixes)


def register_exception_handlers(*, app: FastAPI, settings: Any) -> None:
    """Register all exception handlers on *app*.

    This function should be called exactly once during app creation.
    """

    @app.exception_handler(ValidationError)
    async def _domain_validation_handler(request: Request, exc: ValidationError):
        trace_id = _get_trace_id(request) or uuid.uuid4().hex[:12]
        with (
            set_trace_id(trace_id),
            set_kind("user" if is_user_path(request.url.path) else ""),
            set_request(request.method, request.url.path),
        ):
            biz.warn("请求参数校验失败：详情见字段。", stage="http_validation", 错误=str(exc)[:300])
        return error_response(
            code=ErrorCodes.VALIDATION_ERROR,
            message=str(exc),
            trace_id=trace_id,
            status_code=400,
        )

    @app.exception_handler(NotFoundError)
    async def _domain_not_found_handler(request: Request, exc: NotFoundError):
        trace_id = _get_trace_id(request) or uuid.uuid4().hex[:12]
        return error_response(
            code=ErrorCodes.NOT_FOUND,
            message=str(exc),
            trace_id=trace_id,
            status_code=404,
        )

    @app.exception_handler(ConflictError)
    async def _domain_conflict_handler(request: Request, exc: ConflictError):
        trace_id = _get_trace_id(request) or uuid.uuid4().hex[:12]
        return error_response(
            code=ErrorCodes.CONFLICT,
            message=str(exc),
            trace_id=trace_id,
            status_code=409,
        )

    def _map_app_exception(exc: AppException) -> tuple[str, int, str]:
        category = str(getattr(exc, "category", "unknown") or "unknown")
        message = str(exc)
        code = ErrorCodes.INTERNAL_ERROR
        status_code = 500
        if category == "validation":
            code, status_code = ErrorCodes.VALIDATION_ERROR, 400
        elif category == "permission":
            code, status_code = ErrorCodes.FORBIDDEN, 403
        elif category == "configuration":
            code, status_code = ErrorCodes.CONFIG_ERROR, 500
        elif category in ("temporary", "network", "external_service"):
            code, status_code = ErrorCodes.TEMPORARY_ERROR, 503
        elif category == "database":
            code, status_code = ErrorCodes.INTERNAL_ERROR, 500

        error_code = getattr(exc, "error_code", None)
        if error_code:
            code = str(error_code)
        override_status = getattr(exc, "status_code", None)
        if override_status is not None:
            try:
                status_code = int(override_status)
            except (TypeError, ValueError):
                pass
        return code, status_code, message

    @app.exception_handler(AppException)
    async def _app_exception_handler(request: Request, exc: AppException):
        trace_id = _get_trace_id(request) or uuid.uuid4().hex[:12]
        code, status_code, message = _map_app_exception(exc)
        runtime_policy_details = _build_exception_runtime_policy_details(exc, trace_id=trace_id, error_code=code)
        with (
            set_trace_id(trace_id),
            set_kind("user" if is_user_path(request.url.path) else ""),
            set_request(request.method, request.url.path),
        ):
            if status_code >= 500:
                biz.fail(
                    f"❌ 应用异常：{message[:300]}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                    http_status=status_code,
                    **runtime_policy_details,
                )
            else:
                biz.warn(
                    f"⚠️ 请求异常：{message[:300]}。",
                    http_status=status_code,
                    **runtime_policy_details,
                )
        return error_response(
            code=code,
            message=message,
            trace_id=trace_id,
            details=runtime_policy_details,
            status_code=status_code,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception_handler(request: Request, exc: StarletteHTTPException):
        # Redirect browser form submits to /admin on 401 for HTML accepts.
        try:
            accept = str(request.headers.get("accept", "") or "")
        except (AttributeError, TypeError) as e:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：Accept 头读取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
            accept = ""

        if exc.status_code == 401 and str(request.url.path).startswith("/admin") and "text/html" in accept:
            try:
                request.session["flash"] = {
                    "title": "未登录或登录已过期",
                    "body": "请重新登录后再保存/操作。",
                }
            except Exception:
                biz.warn_once("⚠️ 非关键异常已忽略：异常已抑制。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
            return RedirectResponse(url="/admin", status_code=303)

        # SPA history-mode fallback: 404 + HTML accept + non-API/static path → serve SPA
        if exc.status_code == 404 and _should_serve_spa_for_404(path=str(request.url.path), accept=accept):
            from admin._spa_html import render_spa_html

            return render_spa_html(request)

        trace_id = _get_trace_id(request) or uuid.uuid4().hex[:12]
        runtime_policy_details = _build_exception_runtime_policy_details(
            exc,
            trace_id=trace_id,
            error_code=ErrorCodes.HTTP_ERROR,
        )
        return error_response(
            code=ErrorCodes.HTTP_ERROR,
            message=str(exc.detail),
            trace_id=trace_id,
            details=runtime_policy_details,
            status_code=int(exc.status_code),
        )

    @app.exception_handler(Exception)
    async def _unhandled_exception_handler(request: Request, exc: Exception):
        """Catch-all exception handler that returns trace_id for support correlation."""
        trace_id = _get_trace_id(request)
        if not trace_id:
            try:
                trace_id = uuid.uuid4().hex[:12]
            except (AttributeError, ValueError) as e:
                biz.warn_once(
                    f"⚠️ 非关键异常已忽略：trace_id 生成失败（已忽略） - 原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )
                trace_id = ""

        with (
            set_trace_id(trace_id),
            set_kind("user" if is_user_path(request.url.path) else ""),
            set_request(request.method, request.url.path),
        ):
            biz.exception(
                "❌ 未处理异常",
                trace_id=trace_id,
                path=request.url.path,
                method=request.method,
            )

        debug = False
        try:
            debug = bool(getattr(settings, "DEBUG_ENABLE_DEBUG_API", False))
        except (AttributeError, TypeError) as e:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：调试模式读取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
            debug = False

        details: dict[str, Any] | None = None
        if debug:
            details = {"error_type": type(exc).__name__, "error": str(exc)[:500]}
        runtime_policy_details = _build_exception_runtime_policy_details(
            exc,
            trace_id=trace_id,
            error_code=ErrorCodes.INTERNAL_ERROR,
        )
        if details is None:
            details = runtime_policy_details
        else:
            details = {
                **details,
                **runtime_policy_details,
            }

        return error_response(
            code=ErrorCodes.INTERNAL_ERROR,
            message="Internal server error",
            trace_id=trace_id,
            details=details,
            status_code=500,
        )
