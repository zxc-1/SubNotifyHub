from __future__ import annotations

import asyncio
from typing import Any

from integrations.cloud115 import client as core


async def await_with_timeout(client: Any, coro: Any, *, action: str) -> Any:
    timeout = float(client.timeout or 0)
    try:
        return await asyncio.wait_for(coro, timeout=timeout if timeout > 0 else None)
    except asyncio.TimeoutError as e:
        raise TimeoutError(f"cloud115 {action} timeout after {client.timeout}s") from e


async def sdk_request(
    client: Any,
    *,
    url: str,
    method: str,
    action: str,
    params: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    resp = await client._await_with_timeout(
        client._sdk.request(
            url=url,
            method=method,
            params=params,
            data=data,
            async_=True,
        ),
        action=action,
    )
    return core.check_response(resp)  # type: ignore[misc]


async def offline_download_path(client: Any) -> dict[str, Any]:
    func = getattr(client._sdk, "offline_download_path", None)
    if func is None:
        func = client._sdk.clouddownload_downpath
    resp = await client._await_with_timeout(func(async_=True), action="downpath")
    return core.check_response(resp)  # type: ignore[misc]


async def offline_add_url(client: Any, payload: dict[str, Any]) -> dict[str, Any]:
    func = getattr(client._sdk, "offline_add_url", None)
    if func is None:
        func = getattr(client._sdk, "clouddownload_task_add_url", None)
    if not callable(func):
        raise core.ConfigurationError("p115client 缺少离线 URL 提交方法")
    resp = await client._await_with_timeout(func(payload, async_=True), action="add_url")
    return core.check_response(resp)  # type: ignore[misc]


async def offline_list(client: Any, page: int) -> dict[str, Any]:
    func = getattr(client._sdk, "offline_list", None)
    if func is None:
        func = client._sdk.clouddownload_task_list
    resp = await client._await_with_timeout(func(page, async_=True), action="task_list")
    return core.check_response(resp)  # type: ignore[misc]
