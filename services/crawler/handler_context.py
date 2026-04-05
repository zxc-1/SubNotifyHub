from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

ResponseFactory = Callable[..., dict[str, Any]]


@dataclass(frozen=True, slots=True)
class CrawlerHandlerContext:
    request: Any
    get_pool: Callable[[Any], Any]
    resp_ok: ResponseFactory
    resp_err: ResponseFactory


def ensure_response_envelope(
    payload: Any,
    *,
    resp_ok: ResponseFactory,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return resp_ok(payload)
    if "ok" not in payload:
        return resp_ok(payload)

    normalized = dict(payload)
    normalized.setdefault("data", None)
    normalized.setdefault("meta", {})
    if bool(normalized.get("ok")):
        normalized.setdefault("error", None)
    else:
        normalized.setdefault(
            "error",
            {
                "code": "unknown_error",
                "message": "unknown_error",
                "details": None,
            },
        )
    return normalized
