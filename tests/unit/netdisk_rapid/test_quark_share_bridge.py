from __future__ import annotations

import pytest

from services.netdisk_rapid.models import DetectedShare, SourceCapability, SourceObject
from services.netdisk_rapid.openlist_storage_credentials import QuarkStorageCredential
from services.netdisk_rapid.quark_share_bridge import QuarkShareBridge
from services.netdisk_rapid.quark_share_client import QuarkShareEntry, QuarkShareSession

pytestmark = pytest.mark.asyncio


class CredentialGateway:
    async def get_quark(self, refresh: bool = False):
        return QuarkStorageCredential(2, "/夸克网盘", "cookie-secret")


class QuarkClient:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def open_share(self, share_id, password, cookie):
        return QuarkShareSession(share_id, "token")

    async def list_entries(self, session, parent_fid, cookie):
        if parent_fid == "0":
            return (QuarkShareEntry("dir", "0", "folder", 0, True, "dt"),)
        return (QuarkShareEntry("file", "dir", "a.mkv", 123, False, "ft", "md5", None),)

    async def create_folder(self, parent_fid, name, cookie):
        return "temp-folder"

    async def save_entry(self, session, entry, target_folder_fid, cookie):
        return None

    async def delete_entry(self, fid, cookie):
        self.deleted.append(fid)


class Adapter:
    def __init__(self) -> None:
        self.paths: list[str] = []

    async def object_for_input(self, source):
        path = source.path
        self.paths.append(path)
        return SourceObject(
            provider="openlist",
            identity="openlist:path:dirty",
            path=path,
            name="a.mkv",
            size=123,
            is_dir=False,
            capability=SourceCapability(can_read_range=True, can_get_download_link=True),
            link_url="https://download.invalid/a",
        )

    async def refresh_directory(self, path: str):
        return None

    async def range_reader_for(self, source):
        return object()


async def test_bridge_saves_share_to_isolated_folder_and_releases_it() -> None:
    quark = QuarkClient()
    adapter = Adapter()
    bridge = QuarkShareBridge(CredentialGateway(), quark, adapter, poll_attempts=1)
    detected = DetectedShare("quark_share", "share-id", None, "https://pan.quark.cn/s/share-id", "high")

    result = await bridge.resolve(detected, owner_id="task-1")

    assert result.source.provider == "quark_share"
    assert result.source.size == 123
    assert result.source.identity.startswith("quark-share:")
    assert "share-id" not in result.source.identity
    assert adapter.paths == ["/夸克网盘/SubNotifyHub-Rapid-task-1/a.mkv"]
    assert result.release is not None
    await result.release()
    assert quark.deleted == ["temp-folder"]
    assert "cookie-secret" not in repr(result)


async def test_bridge_cleans_folder_when_openlist_resolution_fails() -> None:
    class FailingAdapter(Adapter):
        async def object_for_input(self, source):
            raise RuntimeError("not visible")

    quark = QuarkClient()
    bridge = QuarkShareBridge(CredentialGateway(), quark, FailingAdapter(), poll_attempts=1)

    try:
        await bridge.resolve(DetectedShare("quark_share", "share-id", None, "url", "high"), owner_id="task")
    except RuntimeError:
        pass

    assert quark.deleted == ["temp-folder"]
