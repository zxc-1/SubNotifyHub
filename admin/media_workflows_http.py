"""FastAPI boundary shared by the authenticated native media routes."""

from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import uuid4

from fastapi import Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import PositiveInt

from api.responses import ApiResponse, error_response, success_response
from core import logging as logctx
from domain.media_workflows.error_messages import user_message
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext

_MAX_STATES = 32
# DELETE sends no body: the revision the client last read travels in the query string.
ExpectedRevision = Annotated[PositiveInt, Query(description="Revision the client last read; a different current revision returns 409 REVISION_CONFLICT")]
_BAD_REQUEST = {"VALIDATION_ERROR", "PATH_OUTSIDE_ALLOWED_ROOT", "TELEGRAM_PHONE_INVALID", "TELEGRAM_API_CREDENTIAL_INVALID", "INVALID_CURSOR"}
_BUSY = {"PROVIDER_RATE_LIMITED", "PLAYBACK_LIMIT_REACHED", "TELEGRAM_FLOOD_WAIT", "TELEGRAM_RATE_LIMITED"}
_UNAVAILABLE = {
    "CREDENTIAL_UNAVAILABLE",
    "EMBY_UNCONFIGURED",
    "RAPID_DISABLED",
    "TARGET_SPACE_UNKNOWN",
    "PLAYBACK_UNAVAILABLE",
    "NOTIFICATION_RECEIPT_UNSUPPORTED",
}


def media_status(code: str) -> int:
    # 401 stays reserved for the admin session (get_admin_user): clients sign out on it, so upstream login and
    # credential failures, such as TELEGRAM_LOGIN_INVALID, fall through to 409 or 503 below.
    if code in _BAD_REQUEST:
        return 422
    if code == "NOT_FOUND":
        return 404
    if code in _BUSY:
        return 429
    if code == "TELEGRAM_SDK_UNAVAILABLE":
        return 503
    if code in {"UPSTREAM_ERROR", "TELEGRAM_PROXY_UNAVAILABLE", "TELEGRAM_NETWORK_UNAVAILABLE", "TELEGRAM_UPSTREAM_ERROR"}:
        return 502
    if code in _UNAVAILABLE or code.startswith(("MEDIA_", "SEARCH_")) and code not in {"SEARCH_RESULT_NOT_READY", "SEARCH_CONFIG_CONFLICT"}:
        return 503
    return 409


_ADMIN_ERRORS = {
    401: "Local administrator authentication is required.",
    403: "The current administrator is not authorized for the requested action.",
    404: "The resource is absent from the current access scope.",
    409: "The action conflicts with the current revision, state, or recorded operation.",
    422: "The request did not satisfy the media API contract.",
    429: "The request was rate limited.",
    502: "The upstream service could not complete the request.",
    503: "The feature, dependency, or credential is unavailable.",
}


class MediaAPIRoute(APIRoute):
    def __init__(self, *args, **kwargs):
        responses = {status: {"description": description, "model": ApiResponse[None]} for status, description in _ADMIN_ERRORS.items()}
        kwargs["responses"] = {**responses, **(kwargs.get("responses") or {})}
        super().__init__(*args, **kwargs)

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except MediaWorkflowError as exc:
                message = user_message(exc.code, exc.message)
                return error_response(exc.code, message, details={**(exc.details or {}), "retryable": exc.retryable}, status_code=media_status(exc.code))
            except RequestValidationError as exc:
                fields = [{"loc": list(e["loc"]), "type": e["type"]} for e in exc.errors()]
                return error_response("VALIDATION_ERROR", "请求字段不符合合同", details={"fields": fields}, status_code=422)

        return handle


def get_media_runtime(request: Request):
    runtime = getattr(request.app.state, "media_workflows", None)
    if runtime is None:
        raise MediaWorkflowError("MEDIA_RUNTIME_UNAVAILABLE", "媒体工作流运行时尚未初始化")
    return runtime


def get_ready_runtime(request: Request):
    runtime = get_media_runtime(request)
    runtime.require_ready()
    return runtime


def media_response(data, status_code: int = 200):
    return success_response(jsonable_encoder(data), trace_id=logctx.get_trace_id() or None, status_code=status_code)


async def with_event_cursor(runtime, read: Callable[[], Awaitable[dict]]) -> dict:
    """Read the event cursor before the list: streaming from it then misses no later change."""
    cursor = await runtime.events.latest_id()
    return {**await read(), "event_cursor": cursor}


def state_filter(value: str | None, allowed: frozenset[str] | None = None) -> tuple[str, ...] | None:
    """Parse a comma-separated state filter into sorted unique states, rejecting unknown ones."""
    if value is None:
        return None
    states = tuple(sorted({part.strip() for part in value.split(",") if part.strip()}))
    unknown = sorted(set(states) - allowed) if allowed is not None else []
    if not states or len(states) > _MAX_STATES or unknown:
        raise MediaWorkflowError("VALIDATION_ERROR", "状态筛选值无效", details={"field": "state", "unknown": unknown})
    return states


def request_context(request: Request, user: str) -> CommandContext:
    backend = get_ready_runtime(request).backend_instance_id
    return CommandContext(
        actor_key=f"admin:{user}",
        origin="admin_api",
        request_id=uuid4().hex,
        trace_id=logctx.get_trace_id() or uuid4().hex,
        backend_instance_id=backend,
        parent_span_id=logctx.get_span_id() or None,
    )
