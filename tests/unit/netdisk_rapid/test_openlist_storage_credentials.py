from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_client import OpenListStorageView
from services.netdisk_rapid.openlist_storage_credentials import OpenListStorageCredentialGateway

pytestmark = pytest.mark.asyncio


class FakeStorageClient:
    def __init__(self, storages=(), details=None) -> None:
        self.storages = tuple(storages)
        self.details = details or {}
        self.list_calls = 0
        self.get_calls = 0

    async def list_storages(self):
        self.list_calls += 1
        await asyncio.sleep(0)
        return self.storages

    async def get_storage(self, storage_id: int):
        self.get_calls += 1
        return self.details[storage_id]


async def test_gateway_selects_first_working_quark_storage() -> None:
    client = FakeStorageClient(
        storages=(
            OpenListStorageView(1, "Quark", "/disabled", "disabled"),
            OpenListStorageView(2, "Quark", "/夸克网盘", "work"),
        ),
        details={2: {"addition": '{"cookie":"__COOKIE_SENTINEL__","root_folder_id":"0"}'}},
    )
    gateway = OpenListStorageCredentialGateway(client)

    result = await gateway.get_quark()

    assert result.storage_id == 2
    assert result.mount_path == "/夸克网盘"
    assert result.cookie == "__COOKIE_SENTINEL__"


@pytest.mark.parametrize("addition", [None, {}, "", "[]", "{}", '{"cookie":""}', '{"cookie":true}', "not-json"])
async def test_gateway_rejects_invalid_addition_without_leaking(addition: object) -> None:
    client = FakeStorageClient(
        storages=(OpenListStorageView(2, "Quark", "/夸克网盘", "work"),),
        details={2: {"addition": addition}},
    )
    gateway = OpenListStorageCredentialGateway(client)

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.get_quark()

    assert exc.value.code == "OPENLIST_QUARK_CREDENTIAL_INVALID"
    assert "cookie" not in exc.value.message.lower()
    assert "not-json" not in exc.value.message


async def test_gateway_reports_missing_working_quark_storage() -> None:
    gateway = OpenListStorageCredentialGateway(FakeStorageClient(storages=(OpenListStorageView(3, "BaiduNetdisk", "/b", "work"),)))

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.get_quark()

    assert exc.value.code == "OPENLIST_QUARK_STORAGE_NOT_CONFIGURED"


async def test_gateway_caches_and_merges_concurrent_requests() -> None:
    now = [datetime(2026, 7, 13, tzinfo=UTC)]
    client = FakeStorageClient(
        storages=(OpenListStorageView(2, "Quark", "/q", "work"),),
        details={2: {"addition": '{"cookie":"secret"}'}},
    )
    gateway = OpenListStorageCredentialGateway(client, ttl_seconds=60, clock=lambda: now[0])

    first, second = await asyncio.gather(gateway.get_quark(), gateway.get_quark())
    assert first == second
    assert client.list_calls == 1
    assert client.get_calls == 1

    await gateway.get_quark()
    assert client.list_calls == 1

    now[0] += timedelta(seconds=61)
    await gateway.get_quark()
    assert client.list_calls == 2


async def test_gateway_refresh_bypasses_cache() -> None:
    client = FakeStorageClient(
        storages=(OpenListStorageView(2, "Quark", "/q", "work"),),
        details={2: {"addition": '{"cookie":"secret"}'}},
    )
    gateway = OpenListStorageCredentialGateway(client)

    await gateway.get_quark()
    await gateway.get_quark(refresh=True)

    assert client.list_calls == 2


async def test_gateway_selects_working_uc_storage() -> None:
    client = FakeStorageClient(
        storages=(OpenListStorageView(4, "UC", "/UC网盘", "work"),),
        details={4: {"addition": '{"cookie":"uc-cookie","root_folder_id":"0"}'}},
    )
    gateway = OpenListStorageCredentialGateway(client)

    result = await gateway.get_uc()

    assert result.storage_id == 4
    assert result.mount_path == "/UC网盘"
    assert result.cookie == "uc-cookie"


async def test_gateway_caches_uc_independently_from_quark_and_refreshes_only_uc() -> None:
    client = FakeStorageClient(
        storages=(
            OpenListStorageView(2, "Quark", "/q", "work"),
            OpenListStorageView(4, "UC", "/u", "work"),
        ),
        details={
            2: {"addition": '{"cookie":"quark-secret"}'},
            4: {"addition": '{"cookie":"uc-secret"}'},
        },
    )
    gateway = OpenListStorageCredentialGateway(client)

    await gateway.get_quark()
    first, second = await asyncio.gather(gateway.get_uc(), gateway.get_uc())
    await gateway.get_uc(refresh=True)
    await gateway.get_quark()

    assert first == second
    assert first.storage_id == 4
    assert client.list_calls == 3
    assert client.get_calls == 3


async def test_gateway_reports_uc_credential_errors_without_quark_wording() -> None:
    client = FakeStorageClient(
        storages=(OpenListStorageView(4, "UC", "/u", "work"),),
        details={4: {"addition": '{"cookie":""}'}},
    )
    gateway = OpenListStorageCredentialGateway(client)

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.get_uc()

    assert exc.value.code == "OPENLIST_QUARK_CREDENTIAL_INVALID"
    assert "UC" in exc.value.message
    assert "夸克" not in exc.value.message


async def test_gateway_reads_aliyun_refresh_token_from_account_storage() -> None:
    client = FakeStorageClient(
        storages=(OpenListStorageView(9, "AliyundriveOpen", "/阿里云盘", "work"),),
        details={9: {"addition": '{"refresh_token":"__ALIYUN_RT__","root_folder_id":"root"}'}},
    )
    gateway = OpenListStorageCredentialGateway(client)

    result = await gateway.get_aliyun()

    assert result.storage_id == 9
    assert result.mount_path == "/阿里云盘"
    assert result.refresh_token == "__ALIYUN_RT__"


async def test_gateway_reports_missing_working_aliyun_storage() -> None:
    gateway = OpenListStorageCredentialGateway(FakeStorageClient(storages=(OpenListStorageView(3, "Quark", "/q", "work"),)))

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.get_aliyun()

    assert exc.value.code == "OPENLIST_QUARK_STORAGE_NOT_CONFIGURED"
    assert "阿里" in exc.value.message


@pytest.mark.parametrize("addition", [None, {}, "", "{}", '{"refresh_token":""}', '{"refresh_token":true}', "not-json"])
async def test_gateway_rejects_invalid_aliyun_addition_without_leaking(addition: object) -> None:
    client = FakeStorageClient(
        storages=(OpenListStorageView(9, "AliyundriveOpen", "/阿里云盘", "work"),),
        details={9: {"addition": addition}},
    )
    gateway = OpenListStorageCredentialGateway(client)

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.get_aliyun()

    assert exc.value.code == "OPENLIST_QUARK_CREDENTIAL_INVALID"
    assert "refresh_token" not in exc.value.message.lower()
    assert "not-json" not in exc.value.message
