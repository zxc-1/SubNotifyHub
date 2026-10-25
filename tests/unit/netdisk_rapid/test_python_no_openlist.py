from __future__ import annotations

from dataclasses import fields

import pytest

from services.admin_config.field_registry import FIELD_REGISTRY
from services.netdisk_rapid.factory import NetdiskRapidRuntimeConfig, build_runtime_config
from settings.cloud115 import Cloud115Settings


def test_openlist_configuration_is_removed_from_runtime_and_admin():
    assert {field.name for field in fields(NetdiskRapidRuntimeConfig)} == {"enabled"}
    assert "NETDISK_RAPID_OPENLIST_BASE_URL" not in Cloud115Settings.__annotations__
    assert "NETDISK_RAPID_OPENLIST_TOKEN" not in Cloud115Settings.__annotations__
    assert "rapid_openlist_base_url" not in FIELD_REGISTRY["cloud115"]
    assert "rapid_openlist_token" not in FIELD_REGISTRY["cloud115"]


def test_runtime_configuration_never_reads_openlist_values():
    class Settings:
        NETDISK_RAPID_ENABLED = True

        def __getattr__(self, name):
            if "OPENLIST" in name:
                raise AssertionError("retired OpenList configuration accessed")
            raise AttributeError(name)

    assert build_runtime_config(Settings()).enabled is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation,args,kwargs",
    [
        ("get_path_item", ("/original",), {}),
        ("list_path", ("/folder",), {}),
        ("get_link", ("/original",), {}),
        ("get_share_item", ("share", None), {}),
        ("get_storage_capabilities", (), {}),
        ("list_storages", (), {}),
        ("create_storage", (), {"mount_path": "/temporary", "driver": "share", "addition": "{}", "remark": "synthetic"}),
        ("delete_storage", (123,), {}),
    ],
)
async def test_retired_http_source_client_cannot_make_requests(operation, args, kwargs):
    from services.netdisk_rapid.errors import NetdiskRapidError
    from services.netdisk_rapid.openlist_client import OpenListHttpApiClient

    class NoNetwork:
        def __getattr__(self, name):
            raise AssertionError(f"retired transport accessed {name}")

    client = OpenListHttpApiClient(base_url="http://127.0.0.1:1", token="synthetic", http_client=NoNetwork())
    with pytest.raises(NetdiskRapidError, match="OPENLIST_RETIRED"):
        await getattr(client, operation)(*args, **kwargs)


@pytest.mark.asyncio
async def test_retired_capability_gateway_cannot_probe_injected_client():
    from services.netdisk_rapid.errors import NetdiskRapidError
    from services.netdisk_rapid.openlist_capabilities import OpenListCapabilityGateway

    class NoNetwork:
        async def get_storage_capabilities(self):
            raise AssertionError("retired capability probe executed")

    with pytest.raises(NetdiskRapidError, match="OPENLIST_RETIRED"):
        await OpenListCapabilityGateway(NoNetwork()).get_capabilities(refresh=True)


@pytest.mark.asyncio
async def test_retired_transfer_and_115_open_cannot_execute():
    from services.netdisk_rapid.errors import NetdiskRapidError
    from services.netdisk_rapid.models import OpenListTransferOperation, RapidUploadRequest
    from services.netdisk_rapid.openlist_transfer_client import OpenListTransferClient
    from services.netdisk_rapid.targets.pan115_open import Pan115OpenRapidStrategy

    with pytest.raises(NetdiskRapidError, match="OPENLIST_RETIRED"):
        await OpenListTransferClient(base_url="http://127.0.0.1:1", token="synthetic", http_client=None).submit(
            OpenListTransferOperation.COPY, "/original", "/target"
        )
    with pytest.raises(NetdiskRapidError, match="TARGET_TYPE_RETIRED"):
        await Pan115OpenRapidStrategy(http_client=None, proof_builder=None, access_token="synthetic").rapid_upload(
            RapidUploadRequest("a", 1, "A" * 40, "B" * 40, "100", "source"), None
        )
