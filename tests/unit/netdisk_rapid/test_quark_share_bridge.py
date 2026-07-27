from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from services.netdisk_rapid import models as rapid_models
from services.netdisk_rapid.models import DetectedShare, SourceCapability, SourceObject
from services.netdisk_rapid.openlist_storage_credentials import QuarkStorageCredential
from services.netdisk_rapid.quark_share_bridge import QuarkShareBridge
from services.netdisk_rapid.quark_share_client import QuarkShareEntry, QuarkShareSession
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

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


async def test_bridge_lists_one_level_entries_without_recursion() -> None:
    class MultiClient(QuarkClient):
        async def list_entries(self, session, parent_fid, cookie):
            if parent_fid == "0":
                return (
                    QuarkShareEntry("f2", "0", "b.mkv", 200, False, "t2", "md5b", None),
                    QuarkShareEntry("d1", "0", "sub", 0, True, "dt"),
                    QuarkShareEntry("f1", "0", "a.mkv", 100, False, "t1", "md5a", None),
                )
            raise AssertionError("must not recurse into subdir when listing one level")

    quark = MultiClient()
    bridge = QuarkShareBridge(CredentialGateway(), quark, Adapter(), poll_attempts=1)
    detected = DetectedShare("quark_share", "share-id", None, "https://pan.quark.cn/s/share-id", "high")

    listing = await bridge.list_share_entries(detected)

    assert listing.total == 3
    names = [entry.name for entry in listing.entries]
    assert names == ["a.mkv", "b.mkv", "sub"]
    by_name = {entry.name: entry for entry in listing.entries}
    assert by_name["sub"].is_dir is True
    assert by_name["sub"].ref == "d1"
    assert by_name["a.mkv"].ref == "f1"
    assert by_name["a.mkv"].size == 100


async def test_bridge_saves_share_to_isolated_folder_and_releases_it() -> None:
    quark = QuarkClient()
    adapter = Adapter()
    bridge = QuarkShareBridge(CredentialGateway(), quark, adapter, poll_attempts=1)
    detected = DetectedShare("quark_share", "share-id", None, "https://pan.quark.cn/s/share-id", "high")

    result = await bridge.resolve(detected, owner_id="task-1")

    assert result.source.provider == "quark_share"
    assert result.source.size == 123
    assert result.source.identity.startswith("quark-share:")
    assert result.resource_id is not None
    assert result.resource_id.startswith("quark_share-saved-share:")
    assert "share-id" not in result.source.identity
    assert adapter.paths == ["/夸克网盘/SubNotifyHub-Rapid-task-1/a.mkv"]
    assert result.release is not None
    await result.release()
    assert quark.deleted == ["temp-folder"]
    assert "cookie-secret" not in repr(result)


async def test_bridge_inspects_first_file_without_saving_or_reading_body() -> None:
    class MetadataOnlyClient(QuarkClient):
        async def create_folder(self, parent_fid, name, cookie):
            raise AssertionError("metadata preview must not create a folder")

        async def save_entry(self, session, entry, target_folder_fid, cookie):
            raise AssertionError("metadata preview must not save the source")

    class MetadataOnlyAdapter(Adapter):
        async def object_for_input(self, source):
            raise AssertionError("metadata preview must not resolve an OpenList body source")

        async def range_reader_for(self, source):
            raise AssertionError("metadata preview must not create a range reader")

    bridge = QuarkShareBridge(CredentialGateway(), MetadataOnlyClient(), MetadataOnlyAdapter(), poll_attempts=1)

    preview = await bridge.inspect_first_file(DetectedShare("quark_share", "share-id", None, "url", "high"))

    assert preview == rapid_models.OpenListMovePreview(name="a.mkv", size=123)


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
            self.acquired = []

        async def upsert_temp_resource(self, record):
            self.records.append(record)
            return record

        async def mark_temp_cleanup_done(self, resource_id, claim_token):
            self.done.append(resource_id)

        async def mark_temp_cleanup_failed(self, resource_id, claim_token, message):
            raise AssertionError(message)

        async def acquire_temp_resource(self, resource_id, owner_id, lease_expires_at, expected_lifecycle_version):
            self.acquired.append((resource_id, owner_id))

        async def upsert_temp_resource_and_acquire(self, record, owner_id, lease_expires_at, expected_lifecycle_version):
            await self.upsert_temp_resource(record)
            await self.acquire_temp_resource(record.resource_id, owner_id, lease_expires_at, expected_lifecycle_version)
            return record, None

        async def reserve_temp_resource_creation(self, record, now, claim_expires_at, claim_token):
            return replace(record, creation_claim_expires_at=claim_expires_at, creation_claim_token=claim_token, lifecycle_version=1)

        async def commit_temp_resource_creation(self, record, owner_id, lease_expires_at, claim_token):
            committed = replace(record, lifecycle_version=1)
            await self.upsert_temp_resource(committed)
            await self.acquire_temp_resource(committed.resource_id, owner_id, lease_expires_at, committed.lifecycle_version)
            return committed, None

        async def abandon_temp_resource_creation(self, resource_id, claim_token):
            return None

        async def release_and_claim_temp_resource_cleanup(self, resource_id, owner_id, now, claim_expires_at, expected_lifecycle_version):
            record = next(record for record in self.records if record.resource_id == resource_id)
            return replace(record, cleanup_claim_token="fake-cleanup-token")

    store = Store()
    quark = QuarkClient()
    bridge = QuarkShareBridge(CredentialGateway(), quark, Adapter(), store=store, poll_attempts=1)

    result = await bridge.resolve(DetectedShare("quark_share", "share-id", None, "url", "high"), owner_id="task")

    assert len(store.records) == 1
    assert store.records[0].resource_type == "provider_saved_share"
    assert store.records[0].file_id == "temp-folder"
    assert result.resource_id == store.records[0].resource_id
    assert store.acquired == [(result.resource_id, "task")]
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


class SelectionClient(QuarkClient):
    """分享树：根有 a.mkv(f1)、b.mkv(f2)、目录 sub(d1)；sub 内有 c.mkv(f3)。"""

    def __init__(self) -> None:
        super().__init__()
        self.saved: list[tuple[str, str]] = []  # (fid, target_folder)

    async def list_entries(self, session, parent_fid, cookie):
        if parent_fid == "0":
            return (
                QuarkShareEntry("f1", "0", "a.mkv", 100, False, "t1", "md5a", None),
                QuarkShareEntry("f2", "0", "b.mkv", 200, False, "t2", "md5b", None),
                QuarkShareEntry("d1", "0", "sub", 0, True, "dt"),
            )
        if parent_fid == "d1":
            return (QuarkShareEntry("f3", "d1", "c.mkv", 300, False, "t3", "md5c", None),)
        raise AssertionError(f"unexpected parent_fid {parent_fid}")

    async def save_entry(self, session, entry, target_folder_fid, cookie):
        self.saved.append((entry.fid, target_folder_fid))


async def test_bridge_save_selection_saves_selected_files_and_returns_openlist_paths() -> None:
    quark = SelectionClient()
    adapter = Adapter()
    bridge = QuarkShareBridge(CredentialGateway(), quark, adapter, poll_attempts=1)
    detected = DetectedShare("quark_share", "share-id", None, "https://pan.quark.cn/s/share-id", "high")

    result = await bridge.save_selection(detected, refs=["f1", "f2"], owner_id="task-sel")

    # 选中的两个文件都被转存到同一临时文件夹
    assert sorted(fid for fid, _ in quark.saved) == ["f1", "f2"]
    assert {folder for _, folder in quark.saved} == {"temp-folder"}
    # 返回可直接 submit_openlist_path 的挂载路径
    assert result.paths == [
        "/夸克网盘/SubNotifyHub-Rapid-task-sel/a.mkv",
        "/夸克网盘/SubNotifyHub-Rapid-task-sel/b.mkv",
    ]
    assert result.resource_id.startswith("quark_share-saved-selection:")
    assert result.release is not None
    await result.release()
    assert quark.deleted == ["temp-folder"]


async def test_bridge_save_selection_expands_selected_directory_recursively() -> None:
    quark = SelectionClient()
    bridge = QuarkShareBridge(CredentialGateway(), quark, Adapter(), poll_attempts=1)
    detected = DetectedShare("quark_share", "share-id", None, "https://pan.quark.cn/s/share-id", "high")

    # 选中目录 d1（整传）：递归展开出目录内文件 f3
    result = await bridge.save_selection(detected, refs=["d1"], owner_id="task-dir")

    assert [fid for fid, _ in quark.saved] == ["f3"]
    assert result.paths == ["/夸克网盘/SubNotifyHub-Rapid-task-dir/c.mkv"]


async def test_bridge_preview_selection_counts_files_recursively_without_saving() -> None:
    quark = SelectionClient()
    bridge = QuarkShareBridge(CredentialGateway(), quark, Adapter(), poll_attempts=1)
    detected = DetectedShare("quark_share", "share-id", None, "https://pan.quark.cn/s/share-id", "high")

    # 选中目录 d1（整传预览）：递归展开出目录内文件 f3（300B），只数不转存。
    file_count, total_bytes = await bridge.preview_selection(detected, refs=["d1"])

    assert file_count == 1
    assert total_bytes == 300
    assert quark.saved == []  # 预览不转存


async def test_bridge_preview_selection_empty_returns_zero() -> None:
    quark = SelectionClient()
    bridge = QuarkShareBridge(CredentialGateway(), quark, Adapter(), poll_attempts=1)
    detected = DetectedShare("quark_share", "share-id", None, "https://pan.quark.cn/s/share-id", "high")

    assert await bridge.preview_selection(detected, refs=[]) == (0, 0)


async def test_bridge_save_selection_rejects_empty_selection() -> None:
    from services.netdisk_rapid.errors import NetdiskRapidError

    quark = SelectionClient()
    bridge = QuarkShareBridge(CredentialGateway(), quark, Adapter(), poll_attempts=1)
    detected = DetectedShare("quark_share", "share-id", None, "https://pan.quark.cn/s/share-id", "high")

    with pytest.raises(NetdiskRapidError) as exc:
        await bridge.save_selection(detected, refs=[], owner_id="task-empty")

    assert exc.value.code == "RAPID_TARGETS_REQUIRED"


class RecordingStore:
    """记录 save_selection 对临时资源做的登记与 owner 租约 acquire（H2 验证用）。"""

    def __init__(self) -> None:
        self.resources: dict[str, object] = {}
        self.acquired: list[tuple[str, str]] = []

    async def upsert_temp_resource(self, record):
        self.resources[record.resource_id] = record
        return record

    async def acquire_temp_resource(self, resource_id, owner_id, lease_expires_at, expected_lifecycle_version):
        self.acquired.append((resource_id, owner_id))
        return None

    async def upsert_temp_resource_and_acquire(self, record, owner_id, lease_expires_at, expected_lifecycle_version):
        await self.upsert_temp_resource(record)
        await self.acquire_temp_resource(record.resource_id, owner_id, lease_expires_at, expected_lifecycle_version)
        return record, None

    async def reserve_temp_resource_creation(self, record, now, claim_expires_at, claim_token):
        return replace(record, creation_claim_expires_at=claim_expires_at, creation_claim_token=claim_token, lifecycle_version=1)

    async def commit_temp_resource_creation(self, record, owner_id, lease_expires_at, claim_token):
        committed = replace(record, lifecycle_version=1)
        await self.upsert_temp_resource(committed)
        await self.acquire_temp_resource(committed.resource_id, owner_id, lease_expires_at, committed.lifecycle_version)
        return committed, None

    async def abandon_temp_resource_creation(self, resource_id, claim_token):
        return None

    async def release_and_claim_temp_resource_cleanup(self, resource_id, owner_id, now, claim_expires_at, expected_lifecycle_version):
        record = self.resources.get(resource_id)
        return replace(record, cleanup_claim_token="fake-cleanup-token") if record is not None else None

    async def mark_temp_cleanup_done(self, resource_id, claim_token):
        return None

    async def mark_temp_cleanup_failed(self, resource_id, claim_token, error_message):
        return None


async def test_bridge_save_selection_acquires_owner_lease_covering_transfer() -> None:
    # H2：转存文件夹必须登记 owner 租约，否则清理服务可能在后台 fire-and-forget 传输中途
    # （按 1h TTL）回收源目录。dynamic 来源靠 hold_mount 做同样保护，bridge 之前缺失。
    from datetime import UTC, datetime, timedelta

    quark = SelectionClient()
    store = RecordingStore()
    bridge = QuarkShareBridge(CredentialGateway(), quark, Adapter(), store=store, poll_attempts=1, selection_lease_seconds=1800)
    detected = DetectedShare("quark_share", "share-id", None, "https://pan.quark.cn/s/share-id", "high")

    before = datetime.now(UTC)
    result = await bridge.save_selection(detected, refs=["f1"], owner_id="task-sel")

    # 登记了临时资源并对同一 resource_id 加了 owner 租约
    assert len(store.resources) == 1
    resource_id = next(iter(store.resources))
    assert [rid for rid, _owner in store.acquired] == [resource_id]
    # 资源 expires_at 与租约对齐、覆盖传输窗口（≥ selection_lease_seconds），
    # 保证 list_due_temp_resources 在租约有效期内跳过它。
    record = store.resources[resource_id]
    assert record.expires_at >= before + timedelta(seconds=1800)
    assert result.paths == ["/夸克网盘/SubNotifyHub-Rapid-task-sel/a.mkv"]


class FailingCreationRegistrationStore(AsyncInMemoryNetdiskRapidStore):
    async def commit_temp_resource_creation(self, *args, **kwargs):
        raise RuntimeError("registration failed")

    async def upsert_temp_resource_and_acquire(self, *args, **kwargs):
        raise RuntimeError("registration failed")


async def test_bridge_resolve_registration_failure_compensates_created_folder() -> None:
    quark = QuarkClient()
    bridge = QuarkShareBridge(
        CredentialGateway(),
        quark,
        Adapter(),
        store=FailingCreationRegistrationStore(),
        poll_attempts=1,
    )

    with pytest.raises(RuntimeError, match="registration failed"):
        await bridge.resolve(DetectedShare("quark_share", "share-id", None, "url", "high"), owner_id="task")

    assert quark.deleted == ["temp-folder"]


async def test_bridge_save_selection_registration_failure_compensates_created_folder() -> None:
    quark = SelectionClient()
    bridge = QuarkShareBridge(
        CredentialGateway(),
        quark,
        Adapter(),
        store=FailingCreationRegistrationStore(),
        poll_attempts=1,
    )
    detected = DetectedShare("quark_share", "share-id", None, "https://pan.quark.cn/s/share-id", "high")

    with pytest.raises(RuntimeError, match="registration failed"):
        await bridge.save_selection(detected, refs=["f1"], owner_id="task-sel")

    assert quark.deleted == ["temp-folder"]


async def test_bridge_failed_compensation_persists_retryable_sanitized_orphan_evidence() -> None:
    class DeleteFailingClient(QuarkClient):
        async def delete_entry(self, fid, cookie):
            await super().delete_entry(fid, cookie)
            raise RuntimeError("Bearer Cookie=secret")

    store = FailingCreationRegistrationStore()
    quark = DeleteFailingClient()
    bridge = QuarkShareBridge(
        CredentialGateway(),
        quark,
        Adapter(),
        store=store,
        poll_attempts=1,
    )

    with pytest.raises(RuntimeError, match="registration failed"):
        await bridge.resolve(DetectedShare("quark_share", "share-id", None, "url", "high"), owner_id="task")

    due = await store.list_due_temp_resources(datetime.now(UTC), limit=10)
    assert len(due) == 1
    orphan = due[0]
    primary_id = orphan.resource_id.split(":orphan:", 1)[0]
    primary = await store.get_temp_resource(primary_id)
    assert primary.cleanup_status == "done"
    assert orphan.resource_id.startswith(f"{primary_id}:orphan:")
    assert orphan.cleanup_status == "failed"
    assert orphan.file_id == "temp-folder"
    assert "secret" not in (orphan.last_error or "")
    assert quark.deleted == ["temp-folder"]


async def test_bridge_compensation_abandon_failure_preserves_registration_error() -> None:
    class FailingStore(AsyncInMemoryNetdiskRapidStore):
        async def commit_temp_resource_creation(self, *args, **kwargs):
            raise RuntimeError("registration failed")

        async def abandon_temp_resource_creation(self, *args, **kwargs):
            raise RuntimeError("Cookie=secret")

    quark = QuarkClient()
    bridge = QuarkShareBridge(
        CredentialGateway(),
        quark,
        Adapter(),
        store=FailingStore(),
        poll_attempts=1,
    )

    with pytest.raises(RuntimeError, match="registration failed") as exc_info:
        await bridge.resolve(DetectedShare("quark_share", "share-id", None, "url", "high"), owner_id="task")

    notes = getattr(exc_info.value, "__notes__", ())
    assert notes == ["reservation abandon failed: RuntimeError"]
    assert "secret" not in repr(notes)
    assert quark.deleted == ["temp-folder"]
