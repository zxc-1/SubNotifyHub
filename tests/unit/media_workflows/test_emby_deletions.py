from types import SimpleNamespace

import pytest

from tests.unit.media_workflows.test_strm_writer import setup_writer
from tests.unit.media_workflows.test_strm_writer import strm_db as _strm_fixture

strm_db = _strm_fixture


def _integration():
    return SimpleNamespace(EMBY_BASE_URL="http://test", EMBY_API_KEY="testing")


@pytest.mark.asyncio
@pytest.mark.parametrize("cloud_proof", [False, True])
async def test_deletion_uses_observed_artifact_not_webhook_path_and_replays_receipt(strm_db, tmp_path, monkeypatch, cloud_proof):
    from application.usecases.media_workflows import emby_servers
    from application.usecases.media_workflows.emby_deletions import EmbyDeletions
    from services.media_workflows.strm.grants import GrantService

    db, secrets, _ = strm_db
    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    writer.grants = GrantService(db, secrets)
    await writer.write(claim, profile, "file", "Film.strm", b"owned")
    foreign = tmp_path / "foreign.strm"
    foreign.write_text("external")
    await db.execute(
        "INSERT INTO mw_emby_servers(server_id,name,enabled,policy_json) VALUES('test','test',1,?)",
        ('{"delete_strm":true,"delete_cloud":true,"notifications":false,"events":[]}',),
    )
    servers = emby_servers.EmbyServers(db, None, _integration)
    from domain.media_workflows.models import CloudEntry
    from services.media_workflows.library.planner import cloud_identity
    from tests.media_workflows_fake_drive import FakeDrive

    class CloudDrive(FakeDrive):
        async def delete(self, binding, file_id, key):
            self.calls.append(("delete", binding, file_id, key))
            del self.entries[binding, file_id]

    drive = CloudDrive()
    entry = CloudEntry("binding", "file", "root", "Film.mkv", False, 100, "a" * 40, None, None)
    drive.add(entry)
    if cloud_proof:
        await db.execute("UPDATE mw_bindings SET principal_digest='principal:binding'")
        async with db.transaction() as tx:
            await writer.jobs.checkpoint_in(tx, claim, "copy", {"state": "running"})
            await writer.receipts.prepare_in(tx, "copy-key", claim.job_id, "copy", "copy", {"binding_id": "binding"}, "copy")
        await writer.receipts.mark_dispatched(claim, "copy-key")
        await writer.receipts.confirm(claim, "copy-key", {"entry": cloud_identity(entry)})
    cleanup = EmbyDeletions(servers, writer.jobs, writer.receipts, writer, drive)
    item = {"Id": "1", "Path": str(tmp_path / "Film.strm")}

    async def fetch(*args):
        return item

    async def identity(*args):
        return "test"

    monkeypatch.setattr(emby_servers, "server_item", fetch)
    from application.usecases.media_workflows import emby_deletions

    monkeypatch.setattr(emby_deletions, "server_item", fetch)
    monkeypatch.setattr(emby_deletions, "server_identity", identity)
    monkeypatch.setattr(emby_servers, "server_identity", identity)
    payload = {"Event": "library.deleted", "Server": {"Id": "test"}, "Item": {"Id": "1", "Path": str(foreign)}}
    assert (await servers.webhook(payload, deletions=cleanup)).job_id is None
    monitored = []
    await servers.webhook({**payload, "Event": "library.new"}, deletions=cleanup, on_known_server=monitored.append)
    assert monitored == [{**payload, "Event": "library.new"}]
    item = None
    first = await servers.webhook(payload, deletions=cleanup)
    assert first.job_id and first.job_id == (await servers.webhook(payload, deletions=cleanup)).job_id
    delete_claim = await writer.jobs.claim("delete-worker", writer.jobs.clock() + emby_deletions.DELETION_WAIT_MS, 60000)
    assert delete_claim.job_id == first.job_id
    execution = SimpleNamespace(claim=delete_claim, job=await writer.jobs.execution_details(delete_claim))
    result = await cleanup.execute(execution)
    assert result.state == "succeeded" and result.result["cloud"] == ("removed" if cloud_proof else "unmanaged")
    assert not (tmp_path / "Film.strm").exists() and foreign.read_text() == "external"
    assert (await writer.receipts.get(first.job_id + ":strm"))["state"] == "confirmed"
    if cloud_proof:
        await db.execute("UPDATE mw_cloud_files SET state='present' WHERE binding_id='binding' AND file_id='file'")
    assert (await cleanup.execute(execution)).state == "succeeded"
    if cloud_proof:
        assert (await db.fetchone("SELECT state FROM mw_cloud_files WHERE binding_id='binding' AND file_id='file'"))[0] == "missing"
    assert len([call for call in drive.calls if call[0] == "delete"]) == int(cloud_proof)


@pytest.mark.asyncio
async def test_delete_can_use_confirmed_strm_source_without_prior_library_new(strm_db, tmp_path, monkeypatch):
    from application.usecases.media_workflows import emby_deletions, emby_servers
    from application.usecases.media_workflows.emby_servers import EmbyServers
    from domain.media_workflows.models import CloudEntry
    from services.media_workflows.strm.grants import GrantService
    from tests.media_workflows_fake_drive import FakeDrive

    db, secrets, _ = strm_db
    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    writer.grants = GrantService(db, secrets)
    await db.execute("UPDATE mw_cloud_files SET sha1=?,pickcode='pick',modified_at_ms=10 WHERE file_id='file'", ("a" * 40,))
    await db.execute("UPDATE mw_bindings SET principal_digest='principal:binding'")
    await writer.write(claim, profile, "file", "Film.strm", b"owned")
    await db.execute(
        "INSERT INTO mw_emby_servers(server_id,name,enabled,policy_json) VALUES('test','test',1,?)",
        ('{"delete_strm":true,"delete_cloud":true,"notifications":false,"events":[]}',),
    )
    servers = EmbyServers(db, None, _integration)

    class CloudDrive(FakeDrive):
        async def delete(self, binding, file_id, key):
            self.calls.append(("delete", binding, file_id, key))
            del self.entries[binding, file_id]

    drive = CloudDrive()
    drive.add(CloudEntry("binding", "file", "root", "Film.mkv", False, 100, "a" * 40, "pick", 10))
    drive.add(CloudEntry("binding", "root", "0", "Media", True, 0, None, None, None))

    async def identity(*_):
        return "test"

    async def missing(*_):
        return None

    async def items(*_):
        return [{"Id": "1", "Path": str(tmp_path / "Film.strm")}]

    monkeypatch.setattr(emby_deletions, "server_identity", identity)
    monkeypatch.setattr(emby_deletions, "server_item", missing)
    monkeypatch.setattr(emby_servers, "server_identity", identity)
    monkeypatch.setattr(emby_servers, "server_items", items)
    assert (await servers.sync_items())["observed"] == 1
    cleanup = emby_deletions.EmbyDeletions(servers, writer.jobs, writer.receipts, writer, drive)
    payload = {"Event": "library.deleted", "Server": {"Id": "test"}, "Item": {"Id": "1", "Path": str(tmp_path / "Film.strm")}}
    receipt = await servers.webhook(payload, deletions=cleanup)
    assert receipt.job_id is not None
    deletion = await writer.jobs.claim("delete-worker", writer.jobs.clock() + emby_deletions.DELETION_WAIT_MS, 60000)
    assert deletion.job_id == receipt.job_id
    execution = SimpleNamespace(claim=deletion, job=await writer.jobs.execution_details(deletion))
    result = await cleanup.execute(execution)
    assert result.state == "succeeded", result
    assert result.result["cloud"] == "removed"
    assert ("binding", "file") not in drive.entries
    assert not (tmp_path / "Film.strm").exists()
    assert (await cleanup.execute(execution)).state == "succeeded"
    assert len([entry for entry in drive.calls if entry[0] == "delete"]) == 1


@pytest.mark.asyncio
async def test_unobserved_webhook_path_is_rejected_even_for_a_managed_artifact(strm_db, tmp_path):
    from application.usecases.media_workflows.emby_deletions import EmbyDeletions
    from application.usecases.media_workflows.emby_servers import EmbyServers
    from tests.media_workflows_fake_drive import FakeDrive

    db, secrets, _ = strm_db
    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    await writer.write(claim, profile, "file", "Film.strm", b"owned")
    await db.execute(
        "INSERT INTO mw_emby_servers(server_id,name,enabled,policy_json) VALUES('test','test',1,?)",
        ('{"delete_strm":true,"delete_cloud":true,"notifications":false,"events":[]}',),
    )
    servers = EmbyServers(db, None, _integration)
    deletions = EmbyDeletions(servers, writer.jobs, writer.receipts, writer, FakeDrive())
    event = await servers.webhook(
        {"Event": "library.deleted", "Server": {"Id": "test"}, "Item": {"Id": "invented", "Path": str(tmp_path / "Film.strm")}}, deletions=deletions
    )
    assert event.job_id is None
    assert (await db.fetchone("SELECT count(*) FROM mw_emby_items"))[0] == 0


@pytest.mark.asyncio
async def test_item_observation_migration_preserves_existing_links(tmp_path, monkeypatch):
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows import migrations
    from services.media_workflows.db import Db
    from services.media_workflows.stores.secrets import SecretsStore
    from tests.unit.media_workflows.test_playback_grants import seed_library

    scripts = migrations.SCRIPTS
    monkeypatch.setattr(migrations, "SCRIPTS", scripts[:13])
    path = tmp_path / "previous.db"
    await migrations.apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    try:
        await seed_library(db)
        secrets = SecretsStore(db, vault)
        _, writer, claim, profile = await setup_writer((db, secrets, path), tmp_path)
        artifact = await writer.write(claim, profile, "file", "Film.strm", b"owned")
        # Version 13 still stored a native API key; migration 018 later drops it and keeps the default server.
        await db.execute("INSERT INTO mw_secrets VALUES('emby-key','emby_api_key','{}','key','fixture',1,NULL)")
        await db.execute(
            """INSERT INTO mw_emby_servers(server_id,name,url,secret_ref,enabled,is_default,policy_json)
               VALUES('fixture','fixture','http://fixture','emby-key',1,1,'{}')"""
        )
        await db.execute("INSERT INTO mw_emby_items VALUES('fixture','one',?,?)", (artifact["artifact_id"], artifact["revision"]))
    finally:
        await db.close()
    monkeypatch.setattr(migrations, "SCRIPTS", scripts)
    assert 14 in (await migrations.apply_migrations(path)).applied
    assert not (await migrations.apply_migrations(path)).applied
    db = await Db.open(path)
    try:
        linked = await db.fetchone("SELECT * FROM mw_emby_items")
        assert (linked["artifact_id"], linked["artifact_revision"], linked["observation_revision"], linked["removed_at_ms"]) == (
            artifact["artifact_id"],
            artifact["revision"],
            1,
            None,
        )
        assert not await db.fetchall("PRAGMA foreign_key_check")
        assert (tmp_path / "Film.strm").read_bytes() == b"owned"
    finally:
        await db.close()
