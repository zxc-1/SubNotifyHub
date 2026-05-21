from __future__ import annotations

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import OpenListInput
from services.netdisk_rapid.openlist_adapter import OpenListAdapter
from services.netdisk_rapid.openlist_client import OpenListPage

pytestmark = pytest.mark.asyncio


class FakeApi:
    def get_path_item(self, path: str):
        return {"name": "a.bin", "path": path, "size": 6, "is_dir": False, "hashinfo": "sha1:" + "a" * 40, "raw_url": "https://download/a"}

    def get_share_item(self, share_id: str, password: str | None, entry_path: str | None = None):
        if entry_path is None:
            return {"name": "root", "path": "/", "size": 0, "is_dir": True}
        return {"name": "a.bin", "path": entry_path, "size": 6, "is_dir": False, "hashinfo": "sha1:" + "b" * 40, "raw_url": "https://download/a"}

    def list_path(self, path: str, page: int = 1, per_page: int = 100):
        if page == 1:
            return OpenListPage(items=({"name": "a.bin", "path": f"{path}/a.bin", "size": 1, "is_dir": False},), page=1, per_page=1, total=2)
        return OpenListPage(items=({"name": "b.bin", "path": f"{path}/b.bin", "size": 1, "is_dir": False},), page=2, per_page=1, total=2)


async def test_openlist_path_identity_uses_hashed_base_storage_path_and_size() -> None:
    adapter = OpenListAdapter(base_url="https://openlist.example", token="token", api_client=FakeApi(), storage_key="main")

    obj = await adapter.object_for_input(OpenListInput("path", "/a.bin", None, None, None))

    assert obj.identity.startswith("openlist:path:")
    assert ":main:/a.bin:6" in obj.identity
    assert "https://openlist.example" not in obj.identity
    assert obj.hashes.sha1 == "A" * 40


async def test_openlist_share_requires_entry_path_for_directory_root() -> None:
    adapter = OpenListAdapter(base_url="https://openlist.example", token="token", api_client=FakeApi())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.object_for_input(OpenListInput("share", None, "sid", "pw", None))

    assert exc_info.value.code == "SOURCE_SHARE_ENTRY_REQUIRED"


async def test_openlist_share_identity_uses_entry_path_or_file_id() -> None:
    adapter = OpenListAdapter(base_url="https://openlist.example", token="token", api_client=FakeApi(), storage_key="main")

    obj = await adapter.object_for_input(OpenListInput("share", "/dir/a.bin", "sid", "pw", None))

    assert obj.identity.startswith("openlist:share:")
    assert ":sid:/dir/a.bin:6" in obj.identity


async def test_openlist_list_directory_paginates_until_done() -> None:
    adapter = OpenListAdapter(base_url="https://openlist.example", token="token", api_client=FakeApi())

    children = await adapter.list_directory("/dir", per_page=1)

    assert [child.name for child in children] == ["a.bin", "b.bin"]
