from __future__ import annotations

import importlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskRecord
from services.netdisk_rapid.native.providers.managed import ManagedTemporaryShareProvider
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class _ManagedClient:
    def __init__(self) -> None:
        self.stage_calls = 0
        self.download_sources: list[dict[str, object]] = []
        self.deleted: list[str] = []

    async def resolve(self, *, share_id: str, entry_ref: str, **_: object) -> dict[str, object]:
        return {
            "id": entry_ref,
            "name": "movie.mkv",
            "size": 4,
            "share_id": share_id,
        }

    async def stage_download(self, *, source: dict[str, object], **_: object) -> dict[str, object]:
        self.stage_calls += 1
        assert source["id"] == "source-1"
        return {"file_id": "saved-1"}

    async def get_download_url(self, *, source: dict[str, object], **_: object) -> dict[str, object]:
        self.download_sources.append(dict(source))
        return {"url": "https://download.example.com/movie.mkv", "headers": {"User-Agent": "fixture"}}

    async def delete_temp_resource(self, *, file_id: str, **_: object) -> None:
        self.deleted.append(file_id)


class _CheckpointedClient(_ManagedClient):
    def __init__(self):
        super().__init__()
        self.files = []

    async def saved_context(self, credential):
        return {"principal": "official-account", "parent_id": "parent"}

    async def create_saved_folder(self, state, credential):
        return "isolated-task-folder"

    async def copy_shared_file(self, state, password, credential):
        self.stage_calls += 1
        self.files = [{"id": "saved-1", "parent_id": "isolated-task-folder", "name": "movie.mkv", "size": 4}]
        return {"file_id": "saved-1"}

    async def list_saved_files(self, state, credential):
        return self.files

    async def delete_saved_file(self, state, file_id, credential):
        self.deleted.append(file_id)
        self.files = []

    async def delete_saved_folder(self, state, credential):
        assert not self.files
        self.deleted.append(state["folder_id"])


class _DownloadTransport:
    async def get(self, *_: object, **__: object) -> object:
        raise AssertionError("the content handle must not fetch before a range is requested")


class _ManagedProvider(ManagedTemporaryShareProvider):
    provider_id = "fixture"
    historical_provider_id = "fixture_share"
    display_name = "Fixture"
    allowed_download_hosts = (".example.com",)


@pytest.mark.parametrize(
    ("provider_class", "provider_id", "historical_provider_id"),
    (
        ("ThunderNativeSourceProvider", "thunder", "thunder_share"),
        ("GuangyaNativeSourceProvider", "guangya", "guangya_share"),
    ),
)
async def test_real_staging_providers_persist_and_delete_their_staged_file(
    provider_class: str,
    provider_id: str,
    historical_provider_id: str,
) -> None:
    module = importlib.import_module(f"services.netdisk_rapid.native.providers.{provider_id}")
    provider_type = getattr(module, provider_class)
    store = AsyncInMemoryNetdiskRapidStore()
    client = _CheckpointedClient() if provider_id == "thunder" else _ManagedClient()
    provider = provider_type(client=client, http_client=_DownloadTransport(), store=store)
    credential = CredentialPayload(values={"access_token": "source-secret"})
    now = datetime.now(UTC)
    task = TransferTaskRecord(
        task_id=f"task-{provider_id}",
        source_type="provider_share_entry",
        provider=historical_provider_id,
        source_identity=f"{provider_id}:share-1:source-1",
        source_path="/movie.mkv",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.REJECT,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NATIVE,
        status=TaskStatus.PENDING,
        created_at=now,
        updated_at=now,
        source_share_id="share-1",
        source_entry_ref="source-1",
        source_entry_path="/movie.mkv",
        source_account_id="account-1",
        source_credential_revision=3,
    )

    source = await provider.resolve(task, credential, access_secret=None)

    assert source.temp_resource is not None
    assert source.temp_resource.kind == f"{provider_id}_saved_share"
    assert (await store.get_temp_resource(source.temp_resource.resource_id)).file_id == "saved-1"
    await provider.cleanup(source.temp_resource, credential, access_secret=None)
    assert client.deleted == (["saved-1", "isolated-task-folder"] if provider_id == "thunder" else ["saved-1"])


def _task(*, resource_id: str | None = None, resource_version: int | None = None) -> TransferTaskRecord:
    now = datetime.now(UTC)
    return TransferTaskRecord(
        task_id="task-1",
        source_type="provider_share_entry",
        provider="fixture_share",
        source_identity="fixture:share-1:source-1",
        source_path="/movie.mkv",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.REJECT,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NATIVE,
        status=TaskStatus.PENDING,
        created_at=now,
        updated_at=now,
        source_share_id="share-1",
        source_entry_ref="source-1",
        source_entry_path="/movie.mkv",
        source_account_id="account-1",
        source_credential_revision=3,
        source_temp_resource_id=resource_id,
        source_temp_resource_version=resource_version,
    )


async def test_managed_provider_persists_staged_file_refreshes_from_it_and_deletes_it() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    client = _ManagedClient()
    provider = _ManagedProvider(client=client, http_client=_DownloadTransport(), store=store)
    credential = CredentialPayload(values={"access_token": "source-secret"})

    source = await provider.resolve(_task(), credential, access_secret=None)

    assert source.temp_resource is not None
    resource = await store.get_temp_resource(source.temp_resource.resource_id)
    assert resource is not None
    assert resource.resource_type == "provider_saved_share"
    assert resource.provider == "fixture"
    assert resource.file_id == "saved-1"
    assert client.stage_calls == 1

    await provider.refresh_content(source, credential, access_secret=None)
    assert client.download_sources == [{"entry_ref": "saved-1", "file_id": "saved-1", "id": "saved-1", "share_id": "share-1"}]

    await provider.cleanup(source.temp_resource, credential, access_secret=None)
    assert client.deleted == ["saved-1"]
    assert (await store.get_temp_resource(source.temp_resource.resource_id)).cleanup_status == "done"


async def test_managed_provider_resumes_owned_staged_file_without_restaging() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    client = _ManagedClient()
    provider = _ManagedProvider(client=client, http_client=_DownloadTransport(), store=store)
    credential = CredentialPayload(values={"access_token": "source-secret"})

    first = await provider.resolve(_task(), credential, access_secret=None)
    assert first.temp_resource is not None
    resumed = await provider.resolve(
        _task(resource_id=first.temp_resource.resource_id, resource_version=first.temp_resource.lifecycle_version),
        credential,
        access_secret=None,
    )

    assert resumed.temp_resource is not None
    assert resumed.temp_resource.resource_id == first.temp_resource.resource_id
    assert client.stage_calls == 1
    await provider.refresh_content(resumed, credential, access_secret=None)
    assert client.download_sources[-1]["entry_ref"] == "saved-1"


async def test_managed_provider_reports_missing_stage_capability_without_leaking_type_error() -> None:
    class ResolveOnlyClient:
        async def resolve(self, *, share_id: str, entry_ref: str, **_: object) -> dict[str, object]:
            return {"id": entry_ref, "name": "movie.mkv", "size": 4, "share_id": share_id}

    provider = _ManagedProvider(
        client=ResolveOnlyClient(),
        http_client=_DownloadTransport(),
        store=AsyncInMemoryNetdiskRapidStore(),
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await provider.resolve(_task(), CredentialPayload(values={"access_token": "source-secret"}), access_secret=None)

    assert exc_info.value.code == "NATIVE_SHARE_CONTRACT_UNAVAILABLE"
    assert "NoneType" not in str(exc_info.value)


async def test_managed_provider_persists_orphan_evidence_when_commit_fails_without_delete_capability() -> None:
    class CommitFailingStore(AsyncInMemoryNetdiskRapidStore):
        async def commit_temp_resource_creation(self, *args: object, **kwargs: object):
            raise RuntimeError("registration failed")

    class StageOnlyClient:
        async def resolve(self, *, share_id: str, entry_ref: str, **_: object) -> dict[str, object]:
            return {"id": entry_ref, "name": "movie.mkv", "size": 4, "share_id": share_id}

        async def stage_download(self, *, source: dict[str, object], **_: object) -> dict[str, object]:
            return {"file_id": "saved-without-delete"}

    store = CommitFailingStore()
    provider = _ManagedProvider(client=StageOnlyClient(), http_client=_DownloadTransport(), store=store)

    with pytest.raises(RuntimeError, match="registration failed"):
        await provider.resolve(_task(), CredentialPayload(values={"access_token": "source-secret"}), access_secret=None)

    primary = await store.get_temp_resource(next(iter(store._temp_resources)))
    assert primary is not None
    assert primary.cleanup_status == "done"
    due = await store.list_due_temp_resources(datetime.now(UTC), limit=10)
    assert len(due) == 1
    orphan = due[0]
    assert orphan.resource_id.startswith(f"{primary.resource_id}:orphan:")
    assert orphan.file_id == "saved-without-delete"
    assert orphan.cleanup_status == "failed"


async def test_managed_provider_preserves_delete_error_when_cleanup_failure_marker_also_fails() -> None:
    class MarkerFailingStore(AsyncInMemoryNetdiskRapidStore):
        async def mark_temp_cleanup_failed(self, *args: object, **kwargs: object):
            raise RuntimeError("cleanup marker unavailable")

    class DeleteFailingClient(_ManagedClient):
        async def delete_temp_resource(self, *, file_id: str, **_: object) -> None:
            self.deleted.append(file_id)
            raise RuntimeError("remote delete failed")

    store = MarkerFailingStore()
    client = DeleteFailingClient()
    provider = _ManagedProvider(client=client, http_client=_DownloadTransport(), store=store)
    source = await provider.resolve(_task(), CredentialPayload(values={"access_token": "source-secret"}), access_secret=None)
    assert source.temp_resource is not None

    with pytest.raises(RuntimeError, match="remote delete failed") as exc_info:
        await provider.cleanup(source.temp_resource, CredentialPayload(values={"access_token": "source-secret"}), access_secret=None)

    notes = getattr(exc_info.value, "__notes__", ())
    assert "cleanup failure marker persistence failed: RuntimeError" in notes
    due = await store.list_due_temp_resources(datetime.now(UTC) + timedelta(minutes=6), limit=10)
    assert [item.file_id for item in due] == ["saved-1"]
    assert due[0].cleanup_status == "cleaning"
    evidence = next(item for item in store._temp_resources.values() if ":orphan:" in item.resource_id)
    assert evidence.file_id == "saved-1"
    assert evidence.cleanup_status == "skipped"


async def test_managed_provider_keeps_cleanup_done_marker_failure_retryable_without_duplicate_evidence_cleanup() -> None:
    class DoneMarkerFailingStore(AsyncInMemoryNetdiskRapidStore):
        async def mark_temp_cleanup_done(self, *args: object, **kwargs: object):
            raise RuntimeError("cleanup completion marker unavailable")

    store = DoneMarkerFailingStore()
    client = _ManagedClient()
    provider = _ManagedProvider(client=client, http_client=_DownloadTransport(), store=store)
    source = await provider.resolve(_task(), CredentialPayload(values={"access_token": "source-secret"}), access_secret=None)
    assert source.temp_resource is not None

    with pytest.raises(RuntimeError, match="cleanup completion marker unavailable"):
        await provider.cleanup(source.temp_resource, CredentialPayload(values={"access_token": "source-secret"}), access_secret=None)

    due = await store.list_due_temp_resources(datetime.now(UTC) + timedelta(minutes=6), limit=10)
    assert [item.file_id for item in due] == ["saved-1"]
    evidence = next(item for item in store._temp_resources.values() if ":orphan:" in item.resource_id)
    assert evidence.cleanup_status == "skipped"
    assert evidence.last_error == "native temporary resource cleanup completion marker failed"


async def test_managed_provider_records_audit_evidence_when_file_id_and_failure_marker_are_missing() -> None:
    class MarkerFailingStore(AsyncInMemoryNetdiskRapidStore):
        async def mark_temp_cleanup_failed(self, *args: object, **kwargs: object):
            raise RuntimeError("cleanup marker unavailable")

    store = MarkerFailingStore()
    client = _ManagedClient()
    provider = _ManagedProvider(client=client, http_client=_DownloadTransport(), store=store)
    source = await provider.resolve(_task(), CredentialPayload(values={"access_token": "source-secret"}), access_secret=None)
    assert source.temp_resource is not None
    record = await store.get_temp_resource(source.temp_resource.resource_id)
    assert record is not None
    store._temp_resources[record.resource_id] = replace(record, file_id=None)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await provider.cleanup(source.temp_resource, CredentialPayload(values={"access_token": "source-secret"}), access_secret=None)

    assert exc_info.value.code == "NATIVE_TEMP_RESOURCE_INVALID"
    assert "cleanup failure marker persistence failed: RuntimeError" in getattr(exc_info.value, "__notes__", ())
    evidence = next(item for item in store._temp_resources.values() if ":orphan:" in item.resource_id)
    assert evidence.file_id is None
    assert evidence.cleanup_status == "skipped"
