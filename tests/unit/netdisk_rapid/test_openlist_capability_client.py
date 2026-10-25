from __future__ import annotations

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_client import OpenListHttpApiClient

pytestmark = pytest.mark.asyncio


class NoProbe:
    def __getattr__(self, name):
        pytest.fail(f"retired capability client probed HTTP: {name}")

    def __str__(self):
        pytest.fail("retired capability client read token")


@pytest.mark.parametrize("base_url", ["https://openlist.example", "", "invalid", None])
@pytest.mark.parametrize("refresh", [False, True])
async def test_storage_capability_probe_is_retired_without_http_or_token_access(base_url, refresh):
    client = OpenListHttpApiClient(base_url=base_url, token=NoProbe(), http_client=NoProbe())

    with pytest.raises(NetdiskRapidError) as error:
        await client.get_storage_capabilities(refresh=refresh)

    assert error.value.code == "OPENLIST_RETIRED"
    assert "legacy_create_probe" not in error.value.message
