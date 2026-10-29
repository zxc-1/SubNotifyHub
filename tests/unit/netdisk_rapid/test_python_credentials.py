from __future__ import annotations

import json

import pytest

from services.netdisk_connections.task_secrets import ShareAccessSecret, TaskSecretService
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore

pytestmark = pytest.mark.asyncio


async def test_credentials_and_task_password_survive_restart_encrypted(tmp_path) -> None:
    from datetime import UTC, datetime, timedelta

    from services.netdisk_rapid.credentials import RapidCredentialStore

    database = tmp_path / "runtime.db"
    store = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    await store.configure_source("quark", {"cookie": "__puus=synthetic-secret"})
    secret = await TaskSecretService(store=store).put(
        owner_type="task",
        owner_id="test-task",
        provider_id="quark",
        secret=ShareAccessSecret("synthetic-password"),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    restarted = RapidCredentialStore(PersistentNetdiskRapidStore(database))

    async with restarted.lease("quark") as credential:
        assert credential.values["cookie"] == "__puus=synthetic-secret"
    async with TaskSecretService(store=restarted).lease(secret_ref=secret, owner_type="task", owner_id="test-task", provider_id="quark") as material:
        assert material.password == "synthetic-password"
    raw = database.read_bytes()
    assert b"synthetic-secret" not in raw and b"synthetic-password" not in raw
    assert "synthetic-secret" not in json.dumps(await restarted.public_sources())
    assert {row[0] for row in await restarted.rapid_store._list_kind("source_credential")} == {"quark"}


async def test_credential_replacement_uses_revision_and_preserves_account_owner(tmp_path) -> None:
    from domain.netdisk_connections.models import CredentialPayload
    from services.netdisk_rapid.credentials import RapidCredentialStore
    from services.netdisk_rapid.errors import NetdiskRapidError

    store = RapidCredentialStore(PersistentNetdiskRapidStore(tmp_path / "runtime.db"))
    await store.configure_source("aliyun", {"refresh_token": "synthetic-refresh"})
    await store.update_credential("aliyun", 1, CredentialPayload({"refresh_token": "new-refresh", "access_token": "new-access"}))
    with pytest.raises(NetdiskRapidError) as error:
        await store.update_credential("aliyun", 1, CredentialPayload({"refresh_token": "stale"}))
    assert error.value.code == "CREDENTIAL_REVISION_CONFLICT"
    async with store.lease("aliyun") as credential:
        assert credential.values["refresh_token"] == "new-refresh"


async def test_lost_key_never_creates_replacement_for_ciphertext(tmp_path) -> None:
    from integrations.netdisk_connections.crypto import CredentialKeyMissingError
    from services.netdisk_rapid.credentials import RapidCredentialStore

    database = tmp_path / "runtime.db"
    store = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    await store.configure_source("quark", {"cookie": "synthetic"})
    keyfile = store.keyring.path
    keyfile.unlink()
    restarted = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    with pytest.raises(CredentialKeyMissingError):
        async with restarted.lease("quark"):
            pass
    assert not keyfile.exists()


async def test_partial_source_credential_edit_keeps_unsubmitted_fields(tmp_path):
    from services.netdisk_rapid.credentials import RapidCredentialStore

    store = RapidCredentialStore(PersistentNetdiskRapidStore(tmp_path / "runtime.db"))
    await store.configure_source("thunder", {"access_token": "original-access", "temp_dir_id": "isolated"})
    await store.configure_source("thunder", {"refresh_token": "new-refresh"})
    async with store.lease("thunder") as credential:
        assert dict(credential.values) == {"access_token": "original-access", "temp_dir_id": "isolated", "refresh_token": "new-refresh"}


async def test_two_store_instances_cannot_both_refresh_same_revision(tmp_path):
    import asyncio

    from domain.netdisk_connections.models import CredentialPayload
    from services.netdisk_rapid.credentials import RapidCredentialStore
    from services.netdisk_rapid.errors import NetdiskRapidError

    database = tmp_path / "runtime.db"
    first = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    second = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    await first.configure_source("aliyun", {"access_token": "original"})
    await second.initialize()
    arrived = 0
    barrier = asyncio.Event()
    for store in (first, second):
        getter = store._get

        async def synchronized_get(kind, key, getter=getter):
            nonlocal arrived
            value = await getter(kind, key)
            if kind == "source_credential" and value["revision"] == 1:
                arrived += 1
                if arrived == 2:
                    barrier.set()
                await barrier.wait()
            return value

        store._get = synchronized_get
    results = await asyncio.gather(
        first.update_credential("aliyun", 1, CredentialPayload({"access_token": "first"})),
        second.update_credential("aliyun", 1, CredentialPayload({"access_token": "second"})),
        return_exceptions=True,
    )
    assert sum(isinstance(value, NetdiskRapidError) and value.code == "CREDENTIAL_REVISION_CONFLICT" for value in results) == 1
    assert sum(not isinstance(value, BaseException) for value in results) == 1
    assert (await first.get_account("aliyun")).credential_revision == 2


async def test_secret_replacement_preserves_durable_old_reference_until_task_commit(tmp_path):
    from datetime import UTC, datetime, timedelta

    from integrations.netdisk_connections.store_errors import TaskSecretConflictError
    from services.netdisk_rapid.credentials import RapidCredentialStore

    store = RapidCredentialStore(PersistentNetdiskRapidStore(tmp_path / "runtime.db"))
    await store.initialize()
    secrets = TaskSecretService(store=store)
    expires = datetime.now(UTC) + timedelta(hours=1)
    old_ref = await secrets.put(owner_type="task", owner_id="task", provider_id="pan123", secret=ShareAccessSecret("old"), expires_at=expires)
    first = await secrets.prepare_replacement_for_task(task_id="task", provider_id="pan123", secret=ShareAccessSecret("first"), expires_at=expires)
    second = await secrets.prepare_replacement_for_task(task_id="task", provider_id="pan123", secret=ShareAccessSecret("second"), expires_at=expires)
    await secrets.apply_replacement(first)
    async with secrets.lease(secret_ref=old_ref, owner_type="task", owner_id="task", provider_id="pan123") as material:
        assert material.password == "old"
    with pytest.raises(TaskSecretConflictError):
        await secrets.apply_replacement(second)
    current = await store.get_task_secret_by_owner(owner_type="task", owner_id="task", provider_id="pan123")
    assert current.secret_ref == first.secret_ref
    await secrets.rollback_replacement(first)
    assert (await store.get_task_secret_by_owner(owner_type="task", owner_id="task", provider_id="pan123")).secret_ref == old_ref


async def test_stale_secret_rollback_cannot_remove_newer_replacement(tmp_path):
    from datetime import UTC, datetime, timedelta

    from integrations.netdisk_connections.store_errors import TaskSecretConflictError
    from services.netdisk_rapid.credentials import RapidCredentialStore

    store = RapidCredentialStore(PersistentNetdiskRapidStore(tmp_path / "runtime.db"))
    await store.initialize()
    secrets = TaskSecretService(store=store)
    expires = datetime.now(UTC) + timedelta(hours=1)
    await secrets.put(owner_type="task", owner_id="task", provider_id="pan123", secret=ShareAccessSecret("old"), expires_at=expires)
    first = await secrets.prepare_replacement_for_task(task_id="task", provider_id="pan123", secret=ShareAccessSecret("first"), expires_at=expires)
    await secrets.apply_replacement(first)
    second = await secrets.prepare_replacement_for_task(task_id="task", provider_id="pan123", secret=ShareAccessSecret("second"), expires_at=expires)
    await secrets.apply_replacement(second)
    with pytest.raises(TaskSecretConflictError):
        await secrets.rollback_replacement(first)
    assert (await store.get_task_secret_by_owner(owner_type="task", owner_id="task", provider_id="pan123")).secret_ref == second.secret_ref


async def test_in_memory_runtime_wrappers_share_keyring():
    from services.netdisk_rapid.credentials import RapidCredentialStore
    from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

    rapid = AsyncInMemoryNetdiskRapidStore()
    first, second = RapidCredentialStore(rapid), RapidCredentialStore(rapid)
    await first.configure_source("quark", {"cookie": "synthetic"})
    async with second.lease("quark") as credential:
        assert credential.values["cookie"] == "synthetic"


async def test_new_secret_service_can_replace_password_immediately_after_restart(tmp_path):
    from datetime import UTC, datetime, timedelta

    from services.netdisk_rapid.credentials import RapidCredentialStore

    database = tmp_path / "runtime.db"
    first = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    await first.initialize()
    expires = datetime.now(UTC) + timedelta(hours=1)
    await TaskSecretService(store=first).put(owner_type="task", owner_id="task", provider_id="pan123", secret=ShareAccessSecret("old"), expires_at=expires)
    restarted = TaskSecretService(store=RapidCredentialStore(PersistentNetdiskRapidStore(database)))
    prepared = await restarted.prepare_replacement_for_task(task_id="task", provider_id="pan123", secret=ShareAccessSecret("new"), expires_at=expires)
    await restarted.apply_replacement(prepared)
    async with restarted.lease(secret_ref=prepared.secret_ref, owner_type="task", owner_id="task", provider_id="pan123") as material:
        assert material.password == "new"


async def test_concurrent_first_configuration_uses_one_key_for_all_sources(tmp_path):
    import asyncio

    from services.netdisk_rapid.credentials import RapidCredentialStore

    database = tmp_path / "runtime.db"
    stores = [RapidCredentialStore(PersistentNetdiskRapidStore(database)) for _ in range(4)]
    for store in stores:
        await store.rapid_store._ensure_connection_initialized()
    await asyncio.gather(
        *(store.configure_source(provider, {"cookie": provider}) for store, provider in zip(stores, ("quark", "uc", "baidu", "cloud189"), strict=True))
    )
    assert len({store.keyring.active_key_id for store in stores}) == 1
    restarted = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    for provider in ("quark", "uc", "baidu", "cloud189"):
        async with restarted.lease(provider) as material:
            assert material.values["cookie"] == provider


async def test_source_credential_clear_marks_source_unconfigured(tmp_path):
    from services.netdisk_rapid.credentials import RapidCredentialStore

    store = RapidCredentialStore(PersistentNetdiskRapidStore(tmp_path / "runtime.db"))
    await store.configure_source("quark", {"cookie": "synthetic"})
    result = await store.configure_source("quark", {"cookie": ""})
    assert result["configured"] is False
    assert next(row for row in await store.public_sources() if row["provider_id"] == "quark")["configured"] is False


async def test_cleared_source_has_no_default_account_and_no_lease(tmp_path):
    # 清除凭据后来源回到「未配置」：匿名可读来源（UC/123）不能再走账号租约拿到空凭据。
    from services.netdisk_rapid.credentials import RapidCredentialStore
    from services.netdisk_rapid.errors import NetdiskRapidError

    store = RapidCredentialStore(PersistentNetdiskRapidStore(tmp_path / "runtime.db"))
    await store.configure_source("uc", {"cookie": "synthetic", "temp_dir_id": "dir"})
    assert await store.get_provider_default("uc") == "uc"

    await store.configure_source("uc", {"cookie": "", "temp_dir_id": ""})
    assert await store.get_provider_default("uc") is None
    with pytest.raises(NetdiskRapidError) as error:
        async with store.lease("uc"):
            pass
    assert error.value.code == "NATIVE_ACCOUNT_UNAVAILABLE"

    result = await store.configure_source("uc", {"cookie": "again"})
    assert result["configured"] is True
    assert await store.get_provider_default("uc") == "uc"
    async with store.lease("uc") as credential:
        assert dict(credential.values) == {"cookie": "again"}


async def test_clear_drops_refresh_metadata_outside_source_fields(tmp_path):
    # 续期会把 expires_in / token_type 写进凭据；清除全部可配置字段后，残留元数据不能让来源仍算「已配置」。
    from domain.netdisk_connections.models import CredentialPayload
    from services.netdisk_rapid.credentials import SOURCE_FIELDS, RapidCredentialStore

    store = RapidCredentialStore(PersistentNetdiskRapidStore(tmp_path / "runtime.db"))
    await store.configure_source("guangya", {"refresh_token": "synthetic-refresh", "temp_dir_id": "dir"})
    rotated = {"access_token": "a", "refresh_token": "r", "temp_dir_id": "dir", "expires_in": 7200, "token_type": "Bearer"}
    await store.update_credential("guangya", 1, CredentialPayload(rotated))

    result = await store.configure_source("guangya", dict.fromkeys(SOURCE_FIELDS["guangya"], ""))
    assert result["configured"] is False
    assert await store.get_provider_default("guangya") is None
    assert next(row for row in await store.public_sources() if row["provider_id"] == "guangya")["configured"] is False


async def test_crashed_secret_replacement_then_retry_removes_all_previous_refs(tmp_path):
    from datetime import UTC, datetime, timedelta

    from services.netdisk_rapid.credentials import RapidCredentialStore
    from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskPatch, TransferTaskRecord

    database = tmp_path / "runtime.db"
    store = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    secrets = TaskSecretService(store=store)
    now, expires = datetime.now(UTC), datetime.now(UTC) + timedelta(hours=1)
    old_ref = await secrets.put(owner_type="task", owner_id="task", provider_id="pan123", secret=ShareAccessSecret("old"), expires_at=expires)
    await store.rapid_store.create_task(
        TransferTaskRecord(
            "task",
            "provider_share_entry",
            "123_share",
            "source",
            "/original.bin",
            "115_normal",
            "100",
            TransferMode.REJECT,
            MaterialMode.STRICT_RAPID,
            SourceStage.NATIVE,
            TaskStatus.FAILED,
            now,
            now,
            source_secret_ref=old_ref,
        )
    )
    interrupted = await secrets.prepare_replacement_for_task(task_id="task", provider_id="pan123", secret=ShareAccessSecret("interrupted"), expires_at=expires)
    await secrets.apply_replacement(interrupted)
    assert (await store.rapid_store.get_task("task")).source_secret_ref == old_ref
    # Restart after the owner pointer changed but the durable task still references the old secret.
    restarted = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    retry = TaskSecretService(store=restarted)
    replacement = await retry.prepare_replacement_for_task(task_id="task", provider_id="pan123", secret=ShareAccessSecret("retry"), expires_at=expires)
    await retry.apply_replacement(replacement)
    await restarted.rapid_store.update_task("task", TransferTaskPatch(source_secret_ref=replacement.secret_ref))
    await retry.finalize_replacement(replacement)
    assert [key for key, _ in await restarted._list("task_secret")] == [replacement.secret_ref]
    await restarted.rapid_store.update_task("task", TransferTaskPatch(status=TaskStatus.SUCCESS))
    await retry.delete(replacement.secret_ref)
    assert await restarted._list("task_secret") == ()
    assert await restarted._list("task_secret_owner") == ()
