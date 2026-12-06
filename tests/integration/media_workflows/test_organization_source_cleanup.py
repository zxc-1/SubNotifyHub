import json
from dataclasses import replace

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry
from services.media_workflows.stores.config import ConfigStore
from tests.integration.media_workflows.test_organization_recovery import _CONTEXT, _components, _preview, _setup
from tests.media_workflows_fake_drive import FakeDrive


class CleanupDrive(FakeDrive):
    def __init__(self):
        super().__init__()
        self.lost = False
        self.unavailable = False
        self.lost_file = None
        self.relocate_on_cleanup = False
        self.move_observations = 0

    async def stat(self, binding, identifier):
        if self.relocate_on_cleanup and identifier == "nfo" and self.entries["binding", "movie"].parent_id != "source":
            self.move_observations += 1
            if self.move_observations == 2:
                self.add(replace(self.entries["binding", "art"], parent_id="target"))
        if self.unavailable and identifier == self.lost_file and (binding, identifier) not in self.entries:
            raise MediaWorkflowError("UPSTREAM_ERROR", "readback unavailable", retryable=True)
        if self.unavailable and identifier == "source" and (binding, identifier) not in self.entries:
            raise MediaWorkflowError("UPSTREAM_ERROR", "readback unavailable", retryable=True)
        return await super().stat(binding, identifier)

    async def delete(self, binding, identifier, key):
        assert identifier != "0" and not any(x.parent_id == identifier for x in self.entries.values())
        self.calls.append(("delete", binding, identifier))
        del self.entries[binding, identifier]
        if self.lost or identifier == self.lost_file:
            self.lost = False
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "reply lost")


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["clean", "lost", "restart", "new_video", "sibling", "root", "nested_target", "changed", "disabled", "copy"])
async def test_source_cleanup_follows_frozen_move_and_preserves_changed_contents(tmp_path, case):
    drive = CleanupDrive()
    path = tmp_path / "org.db"
    await _setup(path, drive)
    db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
    try:
        if case != "disabled":
            row = await db.fetchone("SELECT payload_json FROM mw_config_versions WHERE revision=1")
            config = json.loads(row[0])
            config["organization"]["delete_source_directory"] = True
            await db.execute("UPDATE mw_config_versions SET payload_json=? WHERE revision=1", (json.dumps(config),))
        if case == "nested_target":
            drive.add(replace(await drive.stat("binding", "target"), parent_id="source"))
        if case == "root":
            await db.execute("UPDATE mw_snapshots SET root_id='0' WHERE snapshot_id='snapshot'")
        if case == "sibling":
            drive.add(CloudEntry("binding", "extra", "source", "Keep.nfo", False, 7, None, None, None))
        plan_id = await _preview(jobs, runner, builder, operation_mode="copy" if case == "copy" else "move")
        plan = await plans.get(plan_id)
        if case == "new_video":
            drive.add(CloudEntry("binding", "extra", "source", "New.mkv", False, 7, None, None, None))
        if case == "changed":
            drive.add(replace(await drive.stat("binding", "source"), name="Reassigned"))
        if case in {"lost", "restart"}:
            drive.lost = True
        if case == "restart":
            drive.unavailable = True
        _, receipt = await confirmer.execute(_CONTEXT, "exec", plan_id, expected_revision=1, digest=plan["digest"])
        assert await runner.run_once()
        result = await jobs.get(receipt["job_id"])
        if case == "restart":
            assert result["state"] == "reconciling"
            await db.close()
            drive.unavailable = False
            db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
            assert await runner.run_once()
            assert await runner.run_once()
            result = await jobs.get(receipt["job_id"])
        assert result["state"] == "succeeded", result
        if case in {"clean", "lost", "restart", "disabled"}:
            assert result["result"]["source_cleanup"]["state"] == "removed"
            assert ("binding", "source") not in drive.entries
            assert [c[2] for c in drive.calls if c[0] == "delete"] == ["source"]
            assert (await db.fetchone("SELECT state FROM mw_operation_receipts WHERE kind='organization.remove_source_dir'"))[0] == "confirmed"
        elif case == "copy":
            # Copy mode keeps the source; the only delete is the plan's own staging folder once the copy has left it.
            stage = await db.fetchone("SELECT json_extract(intent_json,'$.file_id') FROM mw_operation_receipts WHERE kind='organization.remove_stage'")
            assert ("binding", "source") in drive.entries and [c[2] for c in drive.calls if c[0] == "delete"] == [stage[0]]
            assert not any(entry.name.startswith("_mw_stage_") for entry in drive.entries.values())
        else:
            assert ("binding", "source") in drive.entries and not [c for c in drive.calls if c[0] == "delete"]
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["reviewed", "changed", "added", "unselected_video", "lost", "automatic", "metadata_only", "moved_parent"])
async def test_reviewed_source_residue_is_frozen_displayed_and_only_removed_after_verified_moves(tmp_path, case):
    from types import SimpleNamespace

    import httpx
    from fastapi import FastAPI

    from admin.routes_base import get_admin_user
    from admin.routes_media_plans import router

    path = tmp_path / "reviewed.db"
    drive = CleanupDrive()
    await _setup(path, drive)
    drive.add(CloudEntry("binding", "art", "source", "Extras", True, 0, None, None, 1))
    residue = CloudEntry("binding", "nfo", "art", "Film.nfo", False, 15, "a" * 40 if case != "metadata_only" else None, None, None)
    drive.add(residue)
    if case == "unselected_video":
        drive.add(CloudEntry("binding", "trailer", "art", "Trailer.MP4", False, 15, "c" * 40, None, None))
    db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
    try:
        config = ConfigStore(db)
        assert (await config.get())["values"]["organization"].get("source_cleanup_mode") == "empty_only"
        async with db.transaction() as tx:
            await config.update_in(tx, 1, {"organization": {"delete_source_directory": True, "source_cleanup_mode": "reviewed_nonvideo"}}, "tester")
        if case == "automatic":
            context = replace(_CONTEXT, origin="scheduler")
            _, created = await builder.create(
                context,
                "auto",
                {
                    "analysis_id": "analysis",
                    "analysis_revision": 1,
                    "selection": {"match_ids": ["match"]},
                    "target_root_id": "target",
                    "operation_mode": "move",
                    "naming": {},
                    "rename": True,
                },
            )
            assert await runner.run_once()
            plan_id = (await jobs.get(created["job_id"]))["result"]["plan_id"]
        else:
            plan_id = await _preview(jobs, runner, builder, operation_mode="move")
        plan = await plans.get(plan_id)
        app = FastAPI()
        app.state.media_workflows = SimpleNamespace(plans=plans, require_ready=lambda: None)
        app.dependency_overrides[get_admin_user] = lambda: "tester"
        app.include_router(router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(f"/api/media/plans/{plan_id}")
        assert response.status_code == 200
        visible = response.json()["data"]["source_cleanup"]
        if case == "automatic":
            assert visible["mode"] == "empty_only" and not visible["files"]
        elif case not in {"unselected_video", "metadata_only"}:
            assert visible["mode"] == "reviewed_nonvideo"
            assert [(item["file_id"], item["name"], item["relative_path"], item["sha1"]) for item in visible["files"]] == [
                ("nfo", "Film.nfo", "Extras/Film.nfo", "a" * 40)
            ]
            assert visible["files"] == plan["inputs"]["source_cleanup_files"]
        if case == "changed":
            drive.add(replace(residue, sha1="b" * 40))
        elif case == "added":
            drive.add(replace(residue, file_id="added", name="new.nfo"))
        elif case == "lost":
            drive.lost_file, drive.unavailable = "nfo", True
        elif case == "moved_parent":
            drive.relocate_on_cleanup = True
        _, receipt = await confirmer.execute(_CONTEXT, "exec", plan_id, expected_revision=plan["revision"], digest=plan["digest"])
        assert await runner.run_once()
        if case == "lost":
            assert (await jobs.get(receipt["job_id"]))["state"] == "reconciling"
            await db.close()
            drive.unavailable = False
            db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
            assert await runner.run_once()
            assert await runner.run_once()
        result = await jobs.get(receipt["job_id"])
        assert result["state"] == "succeeded", result
        deleted = [call[2] for call in drive.calls if call[0] == "delete"]
        if case in {"reviewed", "lost"}:
            assert deleted == ["nfo", "art", "source"]
            assert await db.fetchone("SELECT 1 FROM mw_operation_receipts WHERE kind='organization.remove_source_file' AND state='confirmed'")
        else:
            assert deleted == []
            assert ("binding", "nfo") in drive.entries
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_default_empty_cleanup_removes_empty_child_when_source_root_has_retained_files(tmp_path):
    drive = CleanupDrive()
    path = tmp_path / "partial-empty.db"
    await _setup(path, drive)
    child = CloudEntry("binding", "child", "source", "Episode", True, 0, None, None, None)
    drive.add(child)
    drive.add(replace(await drive.stat("binding", "movie"), parent_id="child"))
    drive.add(CloudEntry("binding", "notes", "source", "Keep.txt", False, 5, None, None, None))
    db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
    try:
        await db.execute("UPDATE mw_cloud_files SET parent_id='child' WHERE file_id='movie'")
        await db.execute(
            """UPDATE mw_snapshot_entries SET metadata_json=json_set(metadata_json,'$.parent_id','child'),
               relative_path='Episode/Original.mkv' WHERE file_id='movie'"""
        )
        plan_id = await _preview(jobs, runner, builder, operation_mode="move")
        plan = await plans.get(plan_id)
        _, receipt = await confirmer.execute(_CONTEXT, "exec", plan_id, expected_revision=1, digest=plan["digest"])
        assert await runner.run_once()
        done = await jobs.get(receipt["job_id"])
        assert done["state"] == "succeeded", done
        assert ("binding", "child") not in drive.entries
        assert ("binding", "source") in drive.entries and ("binding", "notes") in drive.entries
        assert done["result"]["source_cleanup"]["state"] == "partial"
    finally:
        await db.close()
