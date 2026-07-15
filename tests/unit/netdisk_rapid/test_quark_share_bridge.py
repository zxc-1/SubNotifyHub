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

    async def get_uc(self, refresh: bool = False):
        return QuarkStorageCredential(4, "/UC网盘", "uc-cookie-secret")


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


async def test_bridge_persists_cleanup_record_before_saved_file_is_used() -> None:
    class Store:
        def __init__(self) -> None:
            self.records = []
            self.done = []

        async def upsert_temp_resource(self, record):
            self.records.append(record)
            return record

        async def mark_temp_cleanup_done(self, resource_id):
            self.done.append(resource_id)

        async def mark_temp_cleanup_failed(self, resource_id, message):
            raise AssertionError(message)

    store = Store()
    quark = QuarkClient()
    bridge = QuarkShareBridge(CredentialGateway(), quark, Adapter(), store=store, poll_attempts=1)

    result = await bridge.resolve(DetectedShare("quark_share", "share-id", None, "url", "high"), owner_id="task")

    assert len(store.records) == 1
    assert store.records[0].resource_type == "provider_saved_share"
    assert store.records[0].file_id == "temp-folder"
    await result.release()
    assert store.done == [store.records[0].resource_id]


async def test_cleanup_adapter_deletes_saved_quark_folder_by_file_id() -> None:
    from datetime import UTC, datetime

    from services.netdisk_rapid.models import TemporaryResourceRecord
    from services.netdisk_rapid.quark_share_bridge import QuarkSavedShareCleanupAdapter

    quark = QuarkClient()
    bridge = QuarkShareBridge(CredentialGateway(), quark, Adapter(), poll_attempts=1)
    adapter = QuarkSavedShareCleanupAdapter({"quark_share": bridge}, openlist_adapter=object())
    record = TemporaryResourceRecord(
        resource_id="r",
        resource_type="provider_saved_share",
        provider="quark_share",
        mount_path="/q/temp",
        file_id="folder-id",
        source_identity="source",
        expires_at=datetime.now(UTC),
        cleanup_status="pending",
    )

    await adapter.delete_temporary_storage(record)

    assert quark.deleted == ["folder-id"]


async def test_uc_bridge_uses_uc_credentials_and_provider_identity() -> None:
    gateway = CredentialGateway()
    uc = QuarkClient()
    adapter = Adapter()
    bridge = QuarkShareBridge(
        gateway,
        uc,
        adapter,
        provider_name="uc_share",
        credential_method="get_uc",
        identity_prefix="uc-share",
        display_name="UC",
        poll_attempts=1,
    )

    result = await bridge.resolve(
        DetectedShare("uc_share", "share-id", None, "https://drive.uc.cn/s/share-id", "high"),
        owner_id="task-uc",
    )

    assert result.source.provider == "uc_share"
    assert result.source.identity.startswith("uc-share:")
    assert adapter.paths == ["/UC网盘/SubNotifyHub-Rapid-task-uc/a.mkv"]
    assert "uc-cookie-secret" not in repr(result)


async def test_cleanup_adapter_dispatches_uc_saved_share_to_uc_bridge() -> None:
    from datetime import UTC, datetime

    from services.netdisk_rapid.models import TemporaryResourceRecord
    from services.netdisk_rapid.quark_share_bridge import QuarkSavedShareCleanupAdapter

    quark = QuarkClient()
    uc = QuarkClient()
    adapter = QuarkSavedShareCleanupAdapter(
        {
            "quark_share": QuarkShareBridge(CredentialGateway(), quark, Adapter(), poll_attempts=1),
            "uc_share": QuarkShareBridge(
                CredentialGateway(),
                uc,
                Adapter(),
                provider_name="uc_share",
                credential_method="get_uc",
                identity_prefix="uc-share",
                display_name="UC",
                poll_attempts=1,
            ),
        },
        openlist_adapter=object(),
    )
    record = TemporaryResourceRecord(
        resource_id="r-uc",
        resource_type="provider_saved_share",
        provider="uc_share",
        mount_path="/u/temp",
        file_id="uc-folder-id",
        source_identity="source",
        expires_at=datetime.now(UTC),
        cleanup_status="pending",
    )

    await adapter.delete_temporary_storage(record)

    assert quark.deleted == []
    assert uc.deleted == ["uc-folder-id"]
