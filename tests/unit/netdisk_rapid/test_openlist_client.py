from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_client import OpenListHttpApiClient, OpenListLink, OpenListPage, OpenListStorageView

pytestmark = pytest.mark.asyncio


class NoAccess:
    def __getattr__(self, name):
        pytest.fail(f"retired client accessed transport or credential: {name}")

    def __str__(self):
        pytest.fail("retired client evaluated a credential")


@pytest.mark.parametrize(
    ("method", "args", "kwargs"),
    [
        ("get_path_item", ("/movie.mkv",), {}),
        ("get_path_item", ("",), {}),
        ("list_path", ("/movies",), {"page": 1, "per_page": 100}),
        ("get_link", ("/movie.mkv",), {}),
        ("get_share_item", ("share", "file"), {"password": "share-password"}),
        ("list_share", ("share",), {"password": "share-password", "page": 1}),
        ("get_storage_capabilities", (), {}),
        ("list_storages", (), {}),
        ("get_storage", (17,), {}),
        ("list_driver_names", (), {}),
        ("create_storage", (), {"mount_path": "/temporary", "driver": "Quark", "addition": "credential-secret", "remark": "temporary"}),
        ("delete_storage", (17,), {}),
        ("delete_storage", (None,), {}),
    ],
)
async def test_retired_file_and_admin_operations_fail_before_transport_or_credentials(method, args, kwargs):
    client = OpenListHttpApiClient(base_url=NoAccess(), token=NoAccess(), http_client=NoAccess())

    with pytest.raises(NetdiskRapidError) as error:
        await getattr(client, method)(*args, **kwargs)

    assert error.value.code == "OPENLIST_RETIRED"
    assert "Python Rapid" in error.value.message
    assert "credential-secret" not in str(error.value)
    assert "share-password" not in str(error.value)


async def test_historical_openlist_models_remain_readable():
    page = OpenListPage(({"name": "movie.mkv", "size": 4, "is_dir": False},), 1, 1, total=2, next_cursor="2")
    assert page.items[0]["name"] == "movie.mkv"
    assert page.has_more is True
    assert page.next_cursor == "2"
    assert OpenListPage((), 2, 100, total=100).has_more is False
    expires = datetime(2026, 1, 1, tzinfo=UTC)
    link = OpenListLink("https://download.example/history", {}, expires)
    assert link.expires_at == expires
    storage = OpenListStorageView(**{"id": 17, "driver": "Quark", "mount_path": "/history", "status": "work"})
    assert asdict(storage) == {"id": 17, "driver": "Quark", "mount_path": "/history", "status": "work"}
