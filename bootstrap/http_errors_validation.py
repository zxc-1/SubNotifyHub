"""RequestValidationError handler returning the unified SubNotifyHub envelope.

FastAPI's default 422 body (``{"detail": [...]}``) bypasses the project envelope
contract. This handler maps pydantic request validation failures to the same
``{success, error:{code, message}}`` envelope used by every other error path so
clients get a stable ``VALIDATION_ERROR`` code instead of parsing raw detail
lists. The HTTP status stays 422 to preserve existing status-code expectations.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError

from api.responses import ErrorCodes, error_response
from services.netdisk_rapid.sanitization import redact_sensitive_text


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, dict):
        return {str(key): _redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _build_validation_details(exc: RequestValidationError) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    for err in exc.errors():
        loc = err.get("loc", ())
        field = ".".join(str(part) for part in loc if part not in ("body", "query", "path"))
        errors.append(
            {
                "field": field or "(root)",
                "type": str(err.get("type") or ""),
                "message": str(err.get("msg") or ""),
            }
        )
    return {"errors": errors}


async def _request_validation_handler(request: Request, exc: RequestValidationError):
    trace_id = getattr(getattr(request, "state", None), "trace_id", None)
    details = _redact(_build_validation_details(exc))
    return error_response(
        code=ErrorCodes.VALIDATION_ERROR,
        message="request validation failed",
        details=details,
        trace_id=trace_id,
        status_code=422,
    )


def register_validation_exception_handler(*, app: FastAPI, settings: Any = None) -> None:
    """Register the RequestValidationError handler on *app*."""
    app.add_exception_handler(RequestValidationError, _request_validation_handler)
