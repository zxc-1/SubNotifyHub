import asyncio
import json
import shutil
import sqlite3
import sys
from contextlib import closing

import pytest

from services.media_workflows.migrations import SCRIPTS

pytestmark = pytest.mark.asyncio
# Every registered script is applied in order; the newest one adds subscription artwork.
LATEST = len(SCRIPTS)
assert SCRIPTS[-1] == "019_subscription_artwork.sql"


async def test_v10_accounts_choose_first_verified_account_within_each_provider(tmp_path, monkeypatch):
    from services.media_workflows import migrations

    path = tmp_path / "accounts.db"
    with monkeypatch.context() as old:
        old.setattr(migrations, "SCRIPTS", migrations.SCRIPTS[:10])
        await migrations.apply_migrations(path)
        with closing(sqlite3.connect(path)) as conn:
            for n, (provider, enabled) in enumerate([("cloud189", False), ("cloud189", True), ("cloud189", True), ("uc", True)]):
                source = str(n)
                conn.execute("INSERT INTO mw_bindings VALUES(?,?,?,?,1,?,1,?)", (source, provider, source, source, "verified" if enabled else "retired", n))
                conn.execute("INSERT INTO mw_secrets VALUES(?,'cloud_credential','{}','fixture',?,1,NULL)", (source, source))
                conn.execute("INSERT INTO mw_cloud_accounts VALUES(?,?,?,'0',?,1,?,?)", (source, source, source, enabled, n, n))
            conn.commit()
    assert (await migrations.apply_migrations(path)).applied == tuple(range(11, LATEST + 1))
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT * FROM mw_cloud_defaults ORDER BY provider_id").fetchall() == [("cloud189", "1"), ("uc", "3")]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


async def test_v4_schedules_and_occurrences_survive_command_task_migration(tmp_path, monkeypatch):
    from services.media_workflows import migrations
    from services.media_workflows.db import Db
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.schedules import ScheduleStore
    from tests.unit.media_workflows.test_jobs import command

    path = tmp_path / "runtime.db"
    with monkeypatch.context() as old:
        old.setattr(migrations, "SCRIPTS", migrations.SCRIPTS[:4])
        assert (await migrations.apply_migrations(path)).current_version == 4
        db = await Db.open(path)
        try:
            async with db.transaction() as tx:
                sid = await ScheduleStore(db).upsert_in(tx, "strm_profile", "existing", "* * * * *", "UTC", True, now_ms=0)
                job = await JobStore(db).create_in(tx, command("previous"))
                await ScheduleStore(db).advance_in(tx, sid, 120_000, due_at_ms=60_000, count=1, job_id=job.job_id)
        finally:
            await db.close()
    assert (await migrations.apply_migrations(path)).applied == tuple(range(5, LATEST + 1))
    db = await Db.open(path)
    try:
        assert tuple(await db.fetchone("SELECT schedule_id,subject_type,next_run_at_ms FROM mw_schedules")) == (sid, "strm_profile", 120_000)
        assert tuple(await db.fetchone("SELECT schedule_id,due_at_ms,job_id FROM mw_schedule_occurrences")) == (sid, 60_000, job.job_id)
        assert await db.fetchall("PRAGMA foreign_key_check") == []
    finally:
        await db.close()


async def test_v12_upgrade_preserves_completed_run_artifact_observation_and_rename_history(tmp_path, monkeypatch):
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows import migrations
    from services.media_workflows.db import Db
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.schedules import ScheduleStore
    from services.media_workflows.stores.secrets import SecretsStore
    from tests.unit.media_workflows.test_playback_grants import seed_library
    from tests.unit.media_workflows.test_strm_writer import setup_writer

    path = tmp_path / "v12.db"
    with monkeypatch.context() as old:
        old.setattr(migrations, "SCRIPTS", migrations.SCRIPTS[:12])
        assert (await migrations.apply_migrations(path)).current_version == 12
        vault = MediaSecretVault.initialize(path)
        db = await Db.open(path)
        try:
            await seed_library(db)
            secrets = SecretsStore(db, vault)
            _, writer, claim, profile = await setup_writer((db, secrets, path), tmp_path)
            artifact = await writer.write(claim, profile, "file", "Film.strm", b"v12-artifact")
            async with db.transaction() as tx:
                schedules = ScheduleStore(db)
                sid = await schedules.upsert_in(tx, "strm_profile", profile["profile_id"], "* * * * *", "UTC", True, now_ms=0)
                await schedules.advance_in(tx, sid, 120_000, due_at_ms=60_000, count=1, job_id=claim.job_id)
                # Version 12 stored a native Emby key; migration 018 drops it but keeps the server settings.
                await tx.execute("INSERT INTO mw_secrets VALUES('v12-key','emby_api_key','{}','key','v12-server',1,NULL)")
                await tx.execute(
                    """INSERT INTO mw_emby_servers(server_id,name,url,secret_ref,enabled,is_default,policy_json)
                       VALUES('v12-server','Media Library','http://fixture','v12-key',1,1,'{}')"""
                )
                await tx.execute("INSERT INTO mw_emby_items VALUES('v12-server','one',?,?)", (artifact["artifact_id"], artifact["revision"]))
                await tx.execute(
                    """INSERT INTO mw_rename_history(owner_key,original,renamed,timestamp,media_type,title,season,episode)
                       VALUES('library:default','original.mkv','Film.mkv',1,'movie','Film',NULL,NULL)"""
                )
            await writer.jobs.finish(claim, "succeeded", {"written": 1})
        finally:
            await db.close()

    assert (await migrations.apply_migrations(path)).applied == tuple(range(13, LATEST + 1))
    assert (await migrations.apply_migrations(path)).applied == ()
    assert (await migrations.check_schema(path)).current_version == LATEST
    db = await Db.open(path)
    try:
        schedule = await db.fetchone("SELECT schedule_id,subject_type,subject_id,next_run_at_ms FROM mw_schedules")
        assert tuple(schedule) == (sid, "strm_profile", profile["profile_id"], 120_000)
        occurrence = await db.fetchone("SELECT schedule_id,due_at_ms,job_id FROM mw_schedule_occurrences")
        assert tuple(occurrence) == (sid, 60_000, claim.job_id)
        job = await JobStore(db).get(claim.job_id)
        assert job["state"] == "succeeded" and job["result"] == {"written": 1}
        report = await db.fetchone("SELECT artifact_id,artifact_revision,observation_revision,removed_at_ms FROM mw_emby_items")
        assert tuple(report) == (artifact["artifact_id"], artifact["revision"], 1, None)
        server = await db.fetchone("SELECT server_id,name,enabled,retired FROM mw_emby_servers")
        assert tuple(server) == ("v12-server", "Media Library", 1, 0)
        assert not await db.fetchone("SELECT 1 FROM mw_secrets WHERE purpose='emby_api_key'")
        assert tuple(await db.fetchone("SELECT original,renamed,media_type,title FROM mw_rename_history")) == ("original.mkv", "Film.mkv", "movie", "Film")
        assert (tmp_path / "Film.strm").read_bytes() == b"v12-artifact"
        assert await db.fetchall("PRAGMA foreign_key_check") == []
    finally:
        await db.close()


async def test_repeatable_migrations_seed_once_and_enforce_schema(tmp_path):
    from services.media_workflows.config import MediaConfig
    from services.media_workflows.db import Db
    from services.media_workflows.migrations import apply_migrations, check_schema

    path = tmp_path / "library #1" / "runtime.db"
    first = await apply_migrations(path)
    assert first.applied == tuple(range(1, LATEST + 1))
    with closing(sqlite3.connect(path)) as raw:
        identity, rev = raw.execute("SELECT runtime_instance_id, active_config_revision FROM mw_runtime_control").fetchone()
        assert identity and rev == 1
        assert json.loads(raw.execute("SELECT payload_json FROM mw_config_versions").fetchone()[0]) == MediaConfig().model_dump(mode="json")
        tables = {row[0] for row in raw.execute("SELECT name FROM sqlite_master WHERE type='table' AND name GLOB 'mw_*'")}
        assert len(tables) == 53
        assert {"mw_life_monitor_config", "mw_life_monitor_cursors", "mw_life_monitor_pending", "mw_life_monitor_dispatches"} <= tables
        assert raw.execute("SELECT count(*) FROM mw_bindings").fetchone()[0] == 0
    assert (await apply_migrations(path)).applied == ()
    assert (await check_schema(path)).current_version == LATEST
    db = await Db.open(path)
    try:
        async with db.transaction() as tx:
            assert (await tx.fetchone("SELECT runtime_instance_id FROM mw_runtime_control"))[0] == identity
            assert (await tx.fetchone("PRAGMA foreign_keys"))[0] == 1
            assert (await tx.fetchone("PRAGMA busy_timeout"))[0] == 5000
            assert (await tx.fetchone("PRAGMA journal_mode"))[0] == "wal"
            assert not await tx.fetchall("PRAGMA foreign_key_check")
        with pytest.raises(sqlite3.IntegrityError):
            async with db.transaction() as tx:
                await tx.execute("UPDATE mw_runtime_control SET active_config_revision=77")
        with pytest.raises(sqlite3.IntegrityError):
            async with db.transaction() as tx:
                await tx.execute("UPDATE mw_runtime_control SET queue_paused=1")
                await tx.execute("INSERT INTO mw_bindings VALUES ('a','pan115','p','ref',1,'bad',NULL,1)")
        assert (await db.fetchone("SELECT queue_paused FROM mw_runtime_control"))[0] == 0
    finally:
        await db.close()


async def test_missing_schema_checks_are_read_only(tmp_path):
    from domain.media_workflows.errors import MediaWorkflowError
    from services.media_workflows.db import Db
    from services.media_workflows.migrations import apply_migrations, check_schema

    path = tmp_path / "missing" / "runtime.db"
    for checker in (check_schema, Db.open):
        with pytest.raises(MediaWorkflowError, match=".+") as err:
            await checker(path)
        assert err.value.code == "MEDIA_SCHEMA_REQUIRED"
        assert not path.parent.exists()
    unrelated = tmp_path / "other.db"
    with closing(sqlite3.connect(unrelated)) as raw:
        raw.execute("CREATE TABLE unrelated (value TEXT)")
    with pytest.raises(MediaWorkflowError) as err:
        await apply_migrations(unrelated)
    assert err.value.code == "MEDIA_SCHEMA_MISMATCH"
    with closing(sqlite3.connect(unrelated)) as raw:
        assert raw.execute("SELECT name FROM sqlite_master").fetchall() == [("unrelated",)]


@pytest.mark.parametrize(
    "tamper",
    [
        "UPDATE mw_schema_versions SET checksum='changed' WHERE version=2",
        "INSERT INTO mw_schema_versions VALUES (999,'future',0)",
        "DELETE FROM mw_schema_versions WHERE version=3",
        "UPDATE mw_runtime_control SET active_config_revision=99",
        "DROP TABLE mw_artifacts",
        "ALTER TABLE mw_jobs RENAME COLUMN input_json TO params_json",
        ("DROP INDEX mw_jobs_claim;CREATE INDEX mw_jobs_claim ON mw_jobs(state,available_at_ms);"),
    ],
)
async def test_schema_drift_rejected_without_repair(tmp_path, tamper):
    from domain.media_workflows.errors import MediaWorkflowError
    from services.media_workflows.migrations import apply_migrations, check_schema

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    with closing(sqlite3.connect(path)) as raw:
        raw.execute("PRAGMA foreign_keys=OFF")
        raw.executescript(tamper)
        raw.commit()
    for operation in (check_schema, apply_migrations):
        with pytest.raises(MediaWorkflowError) as err:
            await operation(path)
        assert err.value.code == "MEDIA_SCHEMA_MISMATCH"


async def test_interrupted_version_rolls_back_and_can_resume(tmp_path, monkeypatch):
    from services.media_workflows import migrations

    scripts = tmp_path / "sql"
    shutil.copytree(migrations.SQL_DIR, scripts)
    monkeypatch.setattr(migrations, "SQL_DIR", scripts)
    third = scripts / "003_analysis_organization.sql"
    original = third.read_bytes()
    third.write_bytes(original + b"\nSELECT missing_column FROM missing_table;\n")
    path = tmp_path / "runtime.db"
    with pytest.raises(sqlite3.DatabaseError):
        await migrations.apply_migrations(path)
    with closing(sqlite3.connect(path)) as raw:
        assert raw.execute("SELECT version FROM mw_schema_versions ORDER BY version").fetchall() == [(1,), (2,)]
        assert not raw.execute("SELECT name FROM sqlite_master WHERE name='mw_analyses'").fetchall()
    third.write_bytes(original)
    assert (await migrations.apply_migrations(path)).applied == tuple(range(3, LATEST + 1))
    assert (await migrations.check_schema(path)).current_version == LATEST


async def test_explicit_cli_backup_includes_wal_and_preserves_existing_output(tmp_path):
    from services.media_workflows.migrations import check_schema
    from tools.media_workflows_migrate import main

    path = tmp_path / "live.db"
    backup = tmp_path / "backup.db"
    assert await asyncio.to_thread(main, ["check", "--db", str(path)]) != 0
    assert not path.exists()
    assert await asyncio.to_thread(main, ["apply", "--db", str(path)]) == 0
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("UPDATE mw_runtime_control SET queue_paused=1")
        writer.commit()
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE mw_runtime_control SET queue_paused=0")
        assert await asyncio.to_thread(main, ["backup", "--db", str(path), "--output", str(backup)]) == 0
        assert await asyncio.to_thread(main, ["backup", "--db", str(path), "--output", str(backup)]) != 0
    assert (await check_schema(backup)).current_version == LATEST
    with closing(sqlite3.connect(backup)) as raw:
        assert raw.execute("SELECT queue_paused FROM mw_runtime_control").fetchone() == (1,)


@pytest.mark.parametrize("read_only_permissions", [False, True])
async def test_check_clean_wal_without_touching_database_directory(tmp_path, read_only_permissions):
    from services.media_workflows.migrations import apply_migrations, check_schema

    directory = tmp_path / "source"
    path = directory / "runtime.db"
    await apply_migrations(path)
    assert set(directory.iterdir()) == {path}
    if read_only_permissions:
        path.chmod(0o400)
        directory.chmod(0o500)
    try:
        assert (await check_schema(path)).current_version == LATEST
        assert set(directory.iterdir()) == {path}
    finally:
        directory.chmod(0o700)


async def test_check_and_backup_detect_commits_in_crashed_wal_without_shm(tmp_path):
    from services.media_workflows.migrations import apply_migrations, backup_database, check_schema

    directory = tmp_path / "source"
    path = directory / "runtime.db"
    backup = tmp_path / "backup.db"
    await apply_migrations(path)
    worker = """
import os
import sqlite3
import sys

conn = sqlite3.connect(sys.argv[1])
conn.execute("UPDATE mw_runtime_control SET queue_paused=1")
conn.commit()
os._exit(0)
"""
    process = await asyncio.create_subprocess_exec(sys.executable, "-c", worker, str(path))
    assert await process.wait() == 0
    path.with_name(path.name + "-shm").unlink()
    wal = path.with_name(path.name + "-wal")
    assert wal.stat().st_size > 0
    originals = {item.name: item.read_bytes() for item in directory.iterdir()}
    assert (await check_schema(path)).current_version == LATEST
    await asyncio.to_thread(backup_database, path, backup)
    assert {item.name: item.read_bytes() for item in directory.iterdir()} == originals
    with closing(sqlite3.connect(backup)) as raw:
        assert raw.execute("SELECT queue_paused FROM mw_runtime_control").fetchone() == (1,)


async def test_parallel_processes_apply_each_cold_migration_once(tmp_path):
    worker = """
import asyncio
import json
import sys
from pathlib import Path

from services.media_workflows.migrations import apply_migrations

print("ready", flush=True)
for line in sys.stdin:
    try:
        report = asyncio.run(apply_migrations(Path(line.strip())))
        print(json.dumps(report.applied), flush=True)
    except Exception as error:
        print(f"{type(error).__name__}: {error}", flush=True)
"""
    processes = await asyncio.gather(
        *(
            asyncio.create_subprocess_exec(
                sys.executable,
                "-c",
                worker,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
            )
            for _ in range(12)
        )
    )

    async def read_lines():
        return await asyncio.wait_for(asyncio.gather(*(process.stdout.readline() for process in processes)), timeout=15)

    try:
        assert await read_lines() == [b"ready\n"] * len(processes)
        for round_number in range(12):
            path = tmp_path / f"round-{round_number}.db"
            for process in processes:
                process.stdin.write(f"{path}\n".encode())
            output = await read_lines()
            assert all(line.startswith(b"[") for line in output), output
            assert sorted(version for line in output for version in json.loads(line)) == list(range(1, LATEST + 1))
    finally:
        await asyncio.gather(*(process.communicate() for process in processes))


async def test_backup_retains_a_committed_snapshot_during_wal_append(tmp_path, monkeypatch):
    from integrations.media_workflows import sqlite_readonly
    from services.media_workflows.migrations import apply_migrations, backup_database

    path = tmp_path / "source.db"
    backup = tmp_path / "backup.db"
    await apply_migrations(path)
    copyfile = sqlite_readonly.shutil.copyfile
    with closing(sqlite3.connect(path, check_same_thread=False)) as writer:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("UPDATE mw_runtime_control SET queue_paused=1")
        writer.commit()

        def copy_with_concurrent_commit(source, destination):
            result = copyfile(source, destination)
            if source == path:
                writer.execute("UPDATE mw_runtime_control SET queue_paused=0")
                writer.commit()
            return result

        monkeypatch.setattr(sqlite_readonly.shutil, "copyfile", copy_with_concurrent_commit)
        monkeypatch.setattr(sqlite_readonly, "_SNAPSHOT_TIMEOUT_SECONDS", 0)
        await asyncio.to_thread(backup_database, path, backup)
        assert writer.execute("SELECT queue_paused FROM mw_runtime_control").fetchone() == (0,)

    with closing(sqlite3.connect(backup)) as snapshot:
        assert snapshot.execute("SELECT queue_paused FROM mw_runtime_control").fetchone() == (1,)


async def test_v19_existing_subscriptions_start_without_artwork_and_reject_foreign_values(tmp_path, monkeypatch):
    from services.media_workflows import migrations

    path = tmp_path / "artwork.db"
    with monkeypatch.context() as old:
        old.setattr(migrations, "SCRIPTS", migrations.SCRIPTS[:18])
        await migrations.apply_migrations(path)
        with closing(sqlite3.connect(path)) as conn:
            conn.execute(
                "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
                "VALUES ('binding','pan115','principal','env','verified',0)"
            )
            conn.execute(
                """INSERT INTO mw_subscriptions(subscription_id,owner_key,created_by,created_origin,media_type,tmdb_id,title,
                       binding_id,target_root_id,selection_json,policy_json,lifecycle,completion,created_at_ms,updated_at_ms)
                   VALUES ('sub','library:default','admin:test','admin_api','tv',99,'Show','binding','root','{}','{}','active','unknown',0,0)"""
            )
            conn.commit()
    assert (await migrations.apply_migrations(path)).applied == (19,)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT poster_path,backdrop_path,year FROM mw_subscriptions").fetchall() == [(None, None, None)]
        conn.execute("UPDATE mw_subscriptions SET poster_path='/poster.jpg',backdrop_path='/backdrop.jpg',year=2024")
        for column, value in (("poster_path", "https://image.example/poster.jpg"), ("backdrop_path", "backdrop.jpg"), ("year", 99999)):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(f"UPDATE mw_subscriptions SET {column}=?", (value,))
        assert conn.execute("SELECT poster_path,backdrop_path,year FROM mw_subscriptions").fetchall() == [("/poster.jpg", "/backdrop.jpg", 2024)]
