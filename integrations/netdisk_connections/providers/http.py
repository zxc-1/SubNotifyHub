from __future__ import annotations

import inspect
from collections.abc import Mapping
from typing import Any

from ports.netdisk_connections import ProviderAuthError


async def maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


async def response_json(response: Any) -> object:
    parser = getattr(response, "json", None)
    if not callable(parser):
        return response
    return await maybe_await(parser())


def status_error(status: object) -> str | None:
    if not isinstance(status, int) or isinstance(status, bool) or status < 400:
        return None
    if status in {401, 403}:
        return "AUTH_PROVIDER_UNAUTHORIZED"
    if status == 429:
        return "AUTH_PROVIDER_RATE_LIMITED"
    if status >= 500:
        return "AUTH_PROVIDER_UPSTREAM_FAILED"
    return "AUTH_PROVIDER_UNAVAILABLE"


async def request_json(
    client: Any,
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    params: Mapping[str, object] | None = None,
    json: Mapping[str, object] | None = None,
) -> object:
    request = getattr(client, method.lower(), None)
    if not url or not callable(request):
        raise ProviderAuthError("AUTH_PROVIDER_UNAVAILABLE")
    kwargs: dict[str, object] = {"headers": dict(headers or {}), "follow_redirects": False}
    if params is not None:
        kwargs["params"] = dict(params)
    if json is not None:
        kwargs["json"] = dict(json)
    try:
        response = await maybe_await(request(url, **kwargs))
        code = status_error(getattr(response, "status_code", 200))
        if code:
            raise ProviderAuthError(code)
        return await response_json(response)
    except ProviderAuthError:
        raise
    except Exception as exc:
        raise ProviderAuthError("AUTH_PROVIDER_UNAVAILABLE") from exc


__all__ = ["maybe_await", "request_json", "response_json", "status_error"]
