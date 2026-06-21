from __future__ import annotations

from types import SimpleNamespace

import pytest

from integrations.cd2_transport import _call_cloudapi_rpc


class _CloudApiMethod:
    def __init__(self) -> None:
        self.calls: list[tuple[object | None, bool | None]] = []

    async def __call__(self, req=None, async_=None):
        self.calls.append((req, async_))
        if async_ is True:
            raise TypeError("internal business typeerror")
        return {"fallback": True}


@pytest.mark.asyncio
async def test_call_cloudapi_rpc_does_not_mask_internal_typeerror_as_legacy_signature() -> None:
    method = _CloudApiMethod()
    client = SimpleNamespace(_client=SimpleNamespace(GetFoo=method))
    req = {"name": "value"}

    with pytest.raises(TypeError, match="internal business typeerror"):
        await _call_cloudapi_rpc(client, "GetFoo", req)

    assert method.calls == [(req, True)]


class _LegacyCloudApiMethod:
    def __init__(self) -> None:
        self.calls: list[object | None] = []

    async def __call__(self, req=None):
        self.calls.append(req)
        return {"ok": True, "req": req}


@pytest.mark.asyncio
async def test_call_cloudapi_rpc_falls_back_for_legacy_signature_typeerror() -> None:
    method = _LegacyCloudApiMethod()
    client = SimpleNamespace(_client=SimpleNamespace(GetFoo=method))
    req = {"name": "value"}

    result = await _call_cloudapi_rpc(client, "GetFoo", req)

    assert result == {"ok": True, "req": req}
    assert method.calls == [req]
