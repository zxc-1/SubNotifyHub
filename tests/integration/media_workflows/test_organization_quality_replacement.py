"""Organization chooses quality winners before applying verified replacements."""

import json
from dataclasses import asdict, replace

import pytest

from domain.media_workflows.library import CloudEntry
from tests.integration.media_workflows.test_organization_recovery import _CONTEXT, _components, _preview, _setup
from tests.integration.media_workflows.test_organization_source_cleanup import CleanupDrive

pytestmark = pytest.mark.asyncio


async def quality_source(db, drive, resolution="2160p"):
    source = replace(await drive.stat("binding", "movie"), name=f"Movie.2025.{resolution}.mkv")
    drive.add(source)
    await db.execute("UPDATE mw_cloud_files SET name=? WHERE file_id='movie'", (source.name,))
    await db.execute("UPDATE mw_snapshot_entries SET metadata_json=?,relative_path=? WHERE file_id='movie'", (json.dumps(asdict(source)), source.name))
    await db.execute("UPDATE mw_media_matches SET evidence_json=json_set(evidence_json,'$.quality.resolution',?) WHERE match_id='match'", (resolution,))


async def existing(drive, *, name="Movie (2025).mkv", resolution="720p"):
    drive.add(CloudEntry("binding", "folder", "target", "Movie (2025)", True, 0, None, None, None))
    drive.add(CloudEntry("binding", "old", "folder", name, False, 100, "b" * 40, None, None))


@pytest.mark.parametrize("mode", ["copy", "move"])
@pytest.mark.parametrize("same_name", [False, True])
async def test_higher_quality_is_verified_before_old_version_is_deleted(tmp_path, mode, same_name):
    path = tmp_path / "replace.db"
    drive = CleanupDrive()
    await _setup(path, drive)
    db, jobs, analyses, plans, runner, commands, confirmer = await _components(path, drive)
    try:
        await quality_source(db, drive)
        await existing(drive, name="Movie (2025).mkv" if same_name else "Movie.2025.720p.mkv")
        # Existing scanned media identity and quality can prove a renamed old file.
        await db.execute(
            """INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1,state,verified_at_ms)
               VALUES ('binding','old','folder',?,0,100,?,'present',0)""",
            (drive.entries["binding", "old"].name, "b" * 40),
        )
        await db.execute(
            "INSERT INTO mw_episode_files(binding_id,file_id,media_type,tmdb_id,season,episode,verified_at_ms) VALUES ('binding','old','movie',6,-1,-1,0)"
        )
        drive.entries["binding", "old"] = (
            replace(drive.entries["binding", "old"], name="Movie.2025.720p.mkv") if not same_name else drive.entries["binding", "old"]
        )
        # A same-name old version has catalogued quality evidence.
        await db.execute("UPDATE mw_cloud_files SET name='Movie.2025.720p.mkv' WHERE file_id='old'")
        if same_name:
            await db.execute("UPDATE mw_cloud_files SET name=? WHERE file_id='old'", (drive.entries["binding", "old"].name,))
        await db.execute(
            """INSERT INTO mw_media_matches(match_id,analysis_id,binding_id,file_id,group_key,media_type,tmdb_id,evidence_json,confidence,decision)
               VALUES ('old-match','analysis','binding','old','movie:6','movie',6,?,1,'auto')""",
            (json.dumps({"kind": "video", "quality": {"resolution": "720p"}, "canonical": {"title": "Movie", "year": 2025}}),),
        )
        await db.execute("UPDATE mw_episode_files SET match_id='old-match' WHERE file_id='old'")
        plan_id = await _preview(jobs, runner, commands, mode)
        plan = await plans.get(plan_id)
        assert not plan["conflicts"], plan
        assert plan["inputs"]["replacements"][0]["old_files"][0]["file_id"] == "old"
        assert ("binding", "old") in drive.entries
        original_delete = drive.delete
        observed = []

        async def delete(binding, identifier, key):
            if identifier == "old":
                replacements = [entry for entry in drive.entries.values() if entry.parent_id == "folder" and entry.file_id != "old"]
                assert len(replacements) == 1 and replacements[0].sha1 == "sha1"
                observed.append(replacements[0].file_id)
            await original_delete(binding, identifier, key)

        drive.delete = delete
        _, accepted = await confirmer.execute(_CONTEXT, "execute", plan_id, expected_revision=1, digest=plan["digest"])
        assert await runner.run_once()
        done = await jobs.get(accepted["job_id"])
        assert done["state"] == "succeeded", done
        assert observed and ("binding", "old") not in drive.entries
        assert drive.entries["binding", observed[0]].name == "Movie (2025).mkv"
        assert (await analyses.freeze_selection("analysis", 1, {"match_ids": ["match"]}))[0]["organization_target"]["name"] == "Movie (2025).mkv"
    finally:
        await db.close()


async def test_lower_quality_is_skipped_even_when_filename_differs(tmp_path):
    drive = CleanupDrive()
    path = tmp_path / "skip.db"
    await _setup(path, drive)
    db, jobs, _, plans, runner, commands, _ = await _components(path, drive)
    try:
        await quality_source(db, drive, "720p")
        await existing(drive, name="Movie.2025.2160p.mkv")
        plan_id = await _preview(jobs, runner, commands)
        actions = (await plans.actions(plan_id))["items"]
        assert any(action["kind"] == "skip" and action["after"].get("reason_code") == "QUALITY_NOT_BETTER" for action in actions)
        assert not any(action["kind"] in {"copy", "move"} for action in actions)
    finally:
        await db.close()


@pytest.mark.parametrize("change", ["late-hash", "lost-reply", "subscription-reference"])
async def test_quality_replacement_retains_protected_versions_or_reconciles_once(tmp_path, change):
    from domain.media_workflows.errors import MediaWorkflowError

    path = tmp_path / "ownership.db"
    drive = CleanupDrive()
    await _setup(path, drive)
    db, jobs, _, plans, runner, commands, confirmer = await _components(path, drive)
    try:
        await quality_source(db, drive)
        await existing(drive, name="Movie.2025.720p.mkv")
        plan_id = await _preview(jobs, runner, commands)
        plan = await plans.get(plan_id)
        assert plan["inputs"]["replacements"]
        if change == "late-hash":
            drive.add(replace(drive.entries["binding", "old"], sha1="c" * 40))
        if change == "subscription-reference":
            from integrations.media_workflows.secret_vault import MediaSecretVault
            from services.media_workflows.stores.secrets import SecretsStore
            from tests.integration.media_workflows.test_subscription_api import make_commands, operator, tv

            sub = await make_commands((db, SecretsStore(db, MediaSecretVault.open(path)), path))
            # Keep the active organization configuration revision and reference the old file from another workflow.
            await db.execute(
                """INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1)
               VALUES ('binding','old','folder','Movie.2025.720p.mkv',0,100,?)""",
                ("b" * 40,),
            )
            item = (await sub.create(operator(), {**tv(), "target": {"binding_id": "binding", "root_id": "root"}, "lifecycle": "paused"}, "owner"))[
                "subscription"
            ]
            await db.execute(
                """INSERT INTO mw_subscription_deliveries(subscription_id,season,episode,binding_id,file_id,identity_json,saved_at_ms)
                   VALUES (?,1,1,'binding','old','{}',0)""",
                (item["subscription_id"],),
            )
        original_delete, original_stat = drive.delete, drive.stat
        attempted = []
        hidden = False

        async def delete(binding, identifier, key):
            nonlocal hidden
            attempted.append(identifier)
            await original_delete(binding, identifier, key)
            if identifier == "old":
                hidden = True
                raise OSError("reply lost")

        async def stat(binding, identifier):
            nonlocal hidden
            if identifier == "old" and hidden:
                hidden = False
                raise MediaWorkflowError("UPSTREAM_ERROR", "temporarily unavailable")
            return await original_stat(binding, identifier)

        drive.delete, drive.stat = delete, stat
        _, receipt = await confirmer.execute(_CONTEXT, "execute", plan_id, expected_revision=1, digest=plan["digest"])
        assert await runner.run_once()
        done = await jobs.get(receipt["job_id"])
        # The copy's own staging folder is removed once the copy has left it, before any old version is touched.
        stages = [
            row[0]
            for row in await db.fetchall("SELECT json_extract(intent_json,'$.file_id') FROM mw_operation_receipts WHERE kind='organization.remove_stage'")
        ]
        assert len(stages) == 1
        if change == "lost-reply":
            assert done["state"] == "reconciling", done
            assert await runner.run_once()
            assert await runner.run_once()
            assert (await jobs.get(receipt["job_id"]))["state"] == "succeeded"
            assert attempted == [*stages, "old"]
        else:
            assert done["state"] == "partial_success" and attempted == stages, done
            assert ("binding", "old") in drive.entries
    finally:
        await db.close()
