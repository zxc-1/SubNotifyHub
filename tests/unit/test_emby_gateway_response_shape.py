from __future__ import annotations

import pytest

from services.dedup.emby_gateway import EmbyGateway


class _Resp:
    status_code = 200

    def json(self):
        return ["not", "object"]


class _Http:
    async def get(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
        return _Resp()


@pytest.mark.asyncio
async def test_emby_gateway_item_counts_rejects_non_object_json() -> None:
    gateway = EmbyGateway("http://emby.local", "api-key")

    result = await gateway._get_item_counts(_Http())  # noqa: SLF001

    assert result == {}


class _LibraryResp:
    status_code = 200

    def json(self):
        return {"Items": []}


class _LibraryHttp:
    async def get(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
        return _LibraryResp()


@pytest.mark.asyncio
async def test_emby_gateway_libraries_rejects_non_list_json() -> None:
    gateway = EmbyGateway("http://emby.local", "api-key")

    result = await gateway._get_libraries(_LibraryHttp())  # noqa: SLF001

    assert result == []
