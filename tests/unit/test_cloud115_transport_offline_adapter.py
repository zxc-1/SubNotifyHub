from __future__ import annotations

import pytest

from integrations import cloud115_transport as transport
from integrations.cloud115 import client as core


class FakeClient:
    def __init__(self, sdk: object) -> None:
        self._sdk = sdk
        self.actions: list[str] = []

    async def _await_with_timeout(self, coro, *, action: str):
        self.actions.append(action)
        return await coro


@pytest.mark.asyncio
async def test_offline_add_url_uses_clouddownload_task_add_url_when_legacy_alias_missing(monkeypatch) -> None:
    calls: list[tuple[dict[str, str], bool]] = []

    class FakeSdk:
        async def clouddownload_task_add_url(self, payload, *, async_):
            calls.append((payload, async_))
            return {"state": True}

    client = FakeClient(FakeSdk())
    monkeypatch.setattr(core, "check_response", lambda value: value)

    assert await transport.offline_add_url(client, {"url": "magnet:?xt=urn:btih:x"}) == {"state": True}
    assert calls == [({"url": "magnet:?xt=urn:btih:x"}, True)]
    assert client.actions == ["add_url"]


@pytest.mark.asyncio
async def test_offline_add_url_raises_configuration_error_when_sdk_has_no_offline_submit_method() -> None:
    class FakeSdk:
        pass

    client = FakeClient(FakeSdk())

    with pytest.raises(core.ConfigurationError, match="离线 URL 提交方法"):
        await transport.offline_add_url(client, {"url": "magnet:?xt=urn:btih:x"})

    assert client.actions == []
