from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from admin.routes_base import get_admin_user
from admin.routes_media_directory_actions import router
from application.usecases.media_workflows.directory_actions import DirectoryActions
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, DirectoryPage
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.library import LibraryStore
from services.media_workflows.stores.receipts import ReceiptStore
from tests.media_workflows_fake_drive import FakeDrive

ROOT = "/api/media/directory-actions"
WRITES = {"mkdir", "rename", "move", "copy", "delete"}
SOURCE = "source-a"
TARGET = "target-b"


class DirectoryDrive(FakeDrive):
    def __init__(self):
        super().__init__()
        self.hide_stat = False
        self.lose_reply = False
        self.copy_children = True
        for binding_id in ("binding", "other"):
            self.add(CloudEntry(binding_id, SOURCE, "0", "Source", True, 0, None, None, 1))
            self.add(CloudEntry(binding_id, TARGET, "0", "Target", True, 0, None, None, 1))

    async def stat(self, binding_id, file_id):
        if self.hide_stat:
            raise MediaWorkflowError("UPSTREAM_ERROR", "metadata temporarily unavailable")
        return await super().stat(binding_id, file_id)

    async def delete(self, binding_id, file_id, operation_key):
        self.calls.append(("delete", binding_id, file_id, operation_key))
        del self.entries[binding_id, file_id]
        if self.lose_reply:
            self.hide_stat = True
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "delete reply lost")

    async def copy(self, binding_id, file_id, parent_id, operation_key):
        existing = dict(self.entries)
        await super().copy(binding_id, file_id, parent_id, operation_key)
        created = next(entry for key, entry in self.entries.items() if key not in existing)
        if self.copy_children:
            pending = [(file_id, created.file_id)]
            while pending:
                source, target = pending.pop()
                for child in existing.values():
                    if (child.binding_id, child.parent_id) == (binding_id, source):
                        copied = replace(child, file_id=self._new_id(binding_id), parent_id=target)
                        self.add(copied)
                        if copied.is_dir:
                            pending.append((child.file_id, copied.file_id))
        if self.lose_reply:
            self.hide_stat = True
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "copy reply lost")

    @property
    def writes(self):
        return [call for call in self.calls if call[0] in WRITES]


@asynccontextmanager
async def components(path, drive, *, clock=None):
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    async with AsyncExitStack() as stack:
        db = await Db.open(path)
        stack.push_async_callback(db.close)
        await db.execute(
            """INSERT OR IGNORE INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms)
               VALUES ('binding','pan115','principal:binding','env','verified',0),
                      ('other','pan115','principal:other','env','verified',0)"""
        )
        jobs = JobStore(db) if clock is None else JobStore(db, clock=clock)
        actions = DirectoryActions(LibraryStore(db, jobs), jobs, ReceiptStore(db, jobs), IdempotencyStore(db, MediaSecretVault.open(path)), drive)
        registry = JobRegistry()
        registry.register("directory.action", actions.handle, control=actions.control)
        runner = JobRunner(jobs, registry, worker_id="directory-test", lease_ms=5_000, heartbeat_ms=250, clock=clock)
        app = FastAPI()
        app.state.media_workflows = SimpleNamespace(directory_actions=actions, backend_instance_id="native:test", require_ready=lambda: None)
        app.state.actor = "tester"
        app.dependency_overrides[get_admin_user] = lambda: app.state.actor
        app.include_router(router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            yield SimpleNamespace(client=client, jobs=jobs, runner=runner, db=db, app=app)


async def submit(env, path, body, key, expected=202):
    response = await env.client.post(ROOT + path, json=body, headers={"Idempotency-Key": key})
    assert response.status_code == expected, response.text
    return response.json()["data"] if response.is_success else response.json()["error"]


async def preview(env, operation, **body):
    receipt = await submit(env, "/preview", {"operation": operation, "binding_id": "binding", **body}, "preview")
    assert await env.runner.run_once()
    return await env.jobs.get(receipt["job_id"])


async def confirm(env, job, *, key="confirm", expected=202):
    return await submit(env, "/" + job["job_id"] + "/confirm", {"expected_revision": job["revision"], "digest": job["result"]["digest"]}, key, expected)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("operation", "fields", "expected_name", "expected_parent"),
    [
        ("mkdir", {"target_parent_id": TARGET, "name": "Created"}, "Created", TARGET),
        ("rename", {"file_ids": [SOURCE], "name": "Renamed"}, "Renamed", "0"),
        ("move", {"file_ids": [SOURCE], "target_parent_id": TARGET}, "Source", TARGET),
        ("copy", {"file_ids": [SOURCE], "target_parent_id": TARGET}, "Source", TARGET),
    ],
)
async def test_preview_and_confirm_use_one_bound_durable_mutation(tmp_path, operation, fields, expected_name, expected_parent):
    drive = DirectoryDrive()
    async with components(tmp_path / "directory.db", drive) as env:
        frozen = await preview(env, operation, **fields)
        assert frozen["state"] == "succeeded", frozen
        assert "principal_digest" not in frozen["result"]
        response = await env.client.get(f"{ROOT}/{frozen['job_id']}")
        assert response.status_code == 200, response.text
        view = response.json()["data"]
        assert (view["revision"], view["digest"]) == (frozen["revision"], frozen["result"]["digest"])
        assert "principal_digest" not in view
        (action,) = view["actions"]
        assert (action["after"]["name"], action["after"]["parent_id"]) == (expected_name, expected_parent)
        assert drive.writes == []
        env.app.state.actor = "different-admin"
        assert (await confirm(env, frozen, expected=404))["code"] == "NOT_FOUND"
        env.app.state.actor = "tester"
        job = await confirm(env, frozen)
        assert (await confirm(env, frozen, key="new-key"))["job_id"] == job["job_id"]
        assert await env.runner.run_once()
        completed = await env.jobs.get(job["job_id"])
        assert completed["state"] == "succeeded", completed
        assert [(call[0], call[1]) for call in drive.writes] == [(operation, "binding")]
        row = await env.db.fetchone("SELECT state FROM mw_operation_receipts WHERE job_id=?", (job["job_id"],))
        assert row["state"] == "confirmed"
        assert drive.entries["other", SOURCE].name == "Source"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("operation", "fields", "code"),
    [
        ("delete", {"file_ids": ["0"]}, "VALIDATION_ERROR"),
        ("move", {"file_ids": [SOURCE], "target_parent_id": "descendant"}, "VALIDATION_ERROR"),
        ("copy", {"file_ids": [SOURCE], "target_parent_id": TARGET, "target_binding_id": "other"}, "VALIDATION_ERROR"),
    ],
)
async def test_preview_rejects_unsafe_targets(tmp_path, operation, fields, code):
    drive = DirectoryDrive()
    drive.add(CloudEntry("binding", "descendant", SOURCE, "Descendant", True, 0, None, None, None))
    async with components(tmp_path / "directory.db", drive) as env:
        response = await env.client.post(
            ROOT + "/preview", json={"operation": operation, "binding_id": "binding", **fields}, headers={"Idempotency-Key": "preview"}
        )
        if response.status_code == 202:
            assert await env.runner.run_once()
            job = await env.jobs.get(response.json()["data"]["job_id"])
            assert (job["state"], job["error"]["code"]) == ("failed", code)
        else:
            assert response.status_code == 422, response.text
            assert response.json()["error"]["code"] == code
        assert drive.writes == []


@pytest.mark.asyncio
@pytest.mark.parametrize("drift", ["new-descendant", "changed-file", "incomplete-page", None])
async def test_recursive_delete_freezes_tree_and_removes_only_confirmed_entries(tmp_path, drift):
    drive = DirectoryDrive()
    file = CloudEntry("binding", "source-file", SOURCE, "Episode.mkv", False, 5, "sha1", None, 1)
    drive.add(file)
    async with components(tmp_path / "directory.db", drive) as env:
        frozen = await preview(env, "delete", file_ids=[SOURCE], recursive=True)
        assert frozen["state"] == "succeeded", frozen
        assert [action["before"]["file_id"] for action in frozen["result"]["actions"]] == ["source-file", SOURCE]
        if drift == "new-descendant":
            drive.add(replace(file, file_id="new"))
        elif drift == "changed-file":
            drive.add(replace(file, modified_at_ms=2))
        elif drift == "incomplete-page":
            drive.pages["binding", SOURCE, None] = DirectoryPage((), None, False)
        job = await confirm(env, frozen)
        assert await env.runner.run_once()
        result = await env.jobs.get(job["job_id"])
        if drift:
            assert result["state"] == "failed", result
            assert drive.writes == []
        else:
            assert result["state"] == "succeeded", result
            assert [call[2] for call in drive.writes] == ["source-file", SOURCE]
            assert ("binding", TARGET) in drive.entries
            assert ("other", SOURCE) in drive.entries


@pytest.mark.asyncio
async def test_lost_delete_response_is_reconciled_after_reopen(tmp_path):
    drive = DirectoryDrive()
    drive.lose_reply = True
    path = tmp_path / "directory.db"
    async with components(path, drive) as env:
        job = await confirm(env, await preview(env, "delete", file_ids=[SOURCE]))
        assert await env.runner.run_once()
        assert (await env.jobs.get(job["job_id"]))["state"] == "reconciling"
    drive.hide_stat = False
    async with components(path, drive) as env:
        assert await env.runner.run_once()
        result = await env.jobs.get(job["job_id"])
        assert result["state"] == "succeeded", result
        assert [call[2] for call in drive.writes] == [SOURCE]


@pytest.mark.asyncio
async def test_unobservable_write_is_held_for_review_without_redispatch(tmp_path):
    drive = DirectoryDrive()
    drive.lose_reply = True
    async with components(tmp_path / "directory.db", drive) as env:
        job = await confirm(env, await preview(env, "delete", file_ids=[SOURCE]))
        assert await env.runner.run_once()
        assert await env.runner.run_once()
        result = await env.jobs.get(job["job_id"])
        assert result["state"] == "waiting_review", result
        assert result["effects"]["unknown_operations"] == 1
        assert not await env.runner.run_once()
        assert [call[2] for call in drive.writes] == [SOURCE]


@pytest.mark.asyncio
async def test_partial_directory_copy_cannot_be_confirmed_as_complete(tmp_path):
    drive = DirectoryDrive()
    drive.copy_children = False
    drive.add(CloudEntry("binding", "file", SOURCE, "Episode.mkv", False, 5, "sha1", None, 1))
    async with components(tmp_path / "directory.db", drive) as env:
        frozen = await preview(env, "copy", file_ids=[SOURCE], target_parent_id=TARGET)
        job = await confirm(env, frozen)
        assert await env.runner.run_once()
        result = await env.jobs.get(job["job_id"])
        assert result["state"] == "reconciling", result
        assert result["effects"]["unknown_operations"] == 1
        assert [call[0] for call in drive.writes] == ["copy"]


@pytest.mark.asyncio
async def test_copy_freezes_children_and_rejects_a_changed_source_tree(tmp_path):
    drive = DirectoryDrive()
    file = CloudEntry("binding", "file", SOURCE, "Episode.mkv", False, 5, "sha1", None, 1)
    drive.add(file)
    async with components(tmp_path / "directory.db", drive) as env:
        frozen = await preview(env, "copy", file_ids=[SOURCE], target_parent_id=TARGET)
        drive.add(replace(file, sha1="changed"))
        job = await confirm(env, frozen)
        assert await env.runner.run_once()
        result = await env.jobs.get(job["job_id"])
        assert result["state"] == "failed", result
        assert result["error"]["code"] == "PLAN_STALE"
        assert drive.writes == []


@pytest.mark.asyncio
async def test_copy_recovers_complete_tree_after_lost_reply_without_redispatch(tmp_path):
    drive = DirectoryDrive()
    drive.lose_reply = True
    drive.add(CloudEntry("binding", "nested", SOURCE, "Nested", True, 0, None, None, 1))
    drive.add(CloudEntry("binding", "file", "nested", "Episode.mkv", False, 5, "sha1", None, 1))
    path = tmp_path / "directory.db"
    async with components(path, drive) as env:
        job = await confirm(env, await preview(env, "copy", file_ids=[SOURCE], target_parent_id=TARGET))
        assert await env.runner.run_once()
        assert (await env.jobs.get(job["job_id"]))["state"] == "reconciling"
    drive.hide_stat = False
    async with components(path, drive) as env:
        assert await env.runner.run_once()
        result = await env.jobs.get(job["job_id"])
        assert result["state"] == "succeeded", result
        assert [call[0] for call in drive.writes] == ["copy"]


@pytest.mark.asyncio
async def test_cancel_after_uncertain_delete_reconciles_without_deleting_remaining_items(tmp_path):
    drive = DirectoryDrive()
    drive.lose_reply = True
    path = tmp_path / "directory.db"
    async with components(path, drive) as env:
        job = await confirm(env, await preview(env, "delete", file_ids=[SOURCE, TARGET]))
        assert await env.runner.run_once()
        current = await env.jobs.get(job["job_id"])
        assert current["state"] == "reconciling"
        await env.jobs.cancel(job["job_id"], current["revision"])
    drive.hide_stat = False
    async with components(path, drive) as env:
        assert await env.runner.run_once()
        result = await env.jobs.get(job["job_id"])
        assert result["state"] == "cancelled", result
        assert len(result["result"]["confirmed"]) == 1
        assert result["effects"]["unknown_operations"] == 0
        assert len(drive.writes) == 1
        assert sum(("binding", file_id) in drive.entries for file_id in (SOURCE, TARGET)) == 1


class LostDeleteDrive(DirectoryDrive):
    """Loses the reply to deleting the selected entries and cannot read them afterwards; other writes answer normally."""

    def __init__(self, *lost):
        super().__init__()
        self.lost = set(lost)
        self.unreadable = set()

    async def stat(self, binding_id, file_id):
        if file_id in self.unreadable:
            raise MediaWorkflowError("UPSTREAM_ERROR", "metadata temporarily unavailable")
        return await super().stat(binding_id, file_id)

    async def delete(self, binding_id, file_id, operation_key):
        await super().delete(binding_id, file_id, operation_key)
        if file_id in self.lost:
            self.unreadable.add(file_id)
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "delete reply lost")


async def preview_as(env, key, operation, **body):
    receipt = await submit(env, "/preview", {"operation": operation, "binding_id": "binding", **body}, key)
    assert await env.runner.run_once()
    return await env.jobs.get(receipt["job_id"])


@pytest.mark.asyncio
async def test_an_operation_with_an_unknown_outcome_holds_back_only_work_on_its_own_paths(tmp_path):
    drive = LostDeleteDrive("lost")
    drive.add(CloudEntry("binding", "lost", SOURCE, "Lost.mkv", False, 5, "sha1", None, 1))
    drive.add(CloudEntry("binding", "kept", TARGET, "Kept.mkv", False, 5, "sha1", None, 1))
    async with components(tmp_path / "directory.db", drive) as env:
        unsettled = await confirm(env, await preview_as(env, "delete-preview", "delete", file_ids=["lost"]), key="delete")
        assert await env.runner.run_once()
        assert await env.runner.run_once()
        assert (await env.jobs.get(unsettled["job_id"]))["state"] == "waiting_review"

        elsewhere = await confirm(env, await preview_as(env, "rename-preview", "rename", file_ids=["kept"], name="Renamed.mkv"), key="rename")
        assert await env.runner.run_once()
        assert (await env.jobs.get(elsewhere["job_id"]))["state"] == "succeeded"

        same_name = await confirm(env, await preview_as(env, "mkdir-preview", "mkdir", target_parent_id=SOURCE, name="lost.MKV"), key="mkdir")
        assert await env.runner.run_once()
        held = await env.jobs.get(same_name["job_id"])
        assert (held["state"], held["error"]["code"]) == ("waiting_retry", "CLOUD_PATH_BUSY")
        assert [(call[0], call[2]) for call in drive.writes] == [("delete", "lost"), ("rename", "kept")]


@pytest.mark.asyncio
async def test_a_held_review_is_checked_again_on_its_own_and_then_releases_its_path(tmp_path):
    now = [1_000_000]
    drive = LostDeleteDrive("lost")
    drive.add(CloudEntry("binding", "lost", SOURCE, "Lost.mkv", False, 5, "sha1", None, 1))
    async with components(tmp_path / "directory.db", drive, clock=lambda: now[0]) as env:
        unsettled = await confirm(env, await preview_as(env, "delete-preview", "delete", file_ids=["lost"]), key="delete")
        assert await env.runner.run_once()
        assert await env.runner.run_once()
        assert (await env.jobs.get(unsettled["job_id"]))["state"] == "waiting_review"
        held = await confirm(env, await preview_as(env, "mkdir-preview", "mkdir", target_parent_id=SOURCE, name="Lost.mkv"), key="mkdir")
        assert await env.runner.run_once()
        assert (await env.jobs.get(held["job_id"]))["error"]["code"] == "CLOUD_PATH_BUSY"

        drive.unreadable.clear()
        now[0] += 59_999
        assert not await env.runner.run_once()
        now[0] += 1
        assert await env.runner.run_once()
        settled = await env.jobs.get(unsettled["job_id"])
        assert (settled["state"], settled["effects"]["unknown_operations"]) == ("succeeded", 0)
        assert await env.runner.run_once()
        assert (await env.jobs.get(held["job_id"]))["state"] == "succeeded"
        assert [(call[0], call[2]) for call in drive.writes] == [("delete", "lost"), ("mkdir", SOURCE)]


@pytest.mark.asyncio
async def test_marking_an_unreadable_operation_not_applied_releases_its_path(tmp_path):
    now = [1_000_000]
    drive = LostDeleteDrive("lost")
    drive.add(CloudEntry("binding", "lost", SOURCE, "Lost.mkv", False, 5, "sha1", None, 1))
    async with components(tmp_path / "directory.db", drive, clock=lambda: now[0]) as env:
        unsettled = await confirm(env, await preview_as(env, "delete-preview", "delete", file_ids=["lost"]), key="delete")
        assert await env.runner.run_once()
        assert await env.runner.run_once()
        held = await confirm(env, await preview_as(env, "mkdir-preview", "mkdir", target_parent_id=SOURCE, name="Lost.mkv"), key="mkdir")
        assert await env.runner.run_once()
        parked = await env.jobs.get(unsettled["job_id"])
        await env.jobs.mark_not_applied(parked["job_id"], parked["revision"], "115 里已经没有这个文件，按没做成处理")
        now[0] += 60_000
        assert await env.runner.run_once()
        assert (await env.jobs.get(held["job_id"]))["state"] == "succeeded"
        assert (await env.jobs.get(unsettled["job_id"]))["state"] == "cancelled"
        assert [call[0] for call in drive.writes] == ["delete", "mkdir"]


@pytest.mark.asyncio
async def test_unknown_local_writes_hold_back_no_cloud_work_and_unreadable_ones_hold_the_whole_account(tmp_path):
    from tests.media_workflows_support import unsettled_operation

    drive = DirectoryDrive()
    async with components(tmp_path / "directory.db", drive) as env:
        await unsettled_operation(env.db, env.jobs, "write_strm", {"binding_id": "binding", "path_key": "/strm/a.strm"})
        await unsettled_operation(env.db, env.jobs, "something.new", {"binding_id": "other"}, binding_id="other")
        renamed = await confirm(env, await preview_as(env, "rename-preview", "rename", file_ids=[SOURCE], name="Renamed"), key="rename")
        assert await env.runner.run_once()
        assert (await env.jobs.get(renamed["job_id"]))["state"] == "succeeded"

        await unsettled_operation(env.db, env.jobs, "something.new", {"binding_id": "binding"})
        moved = await confirm(env, await preview_as(env, "move-preview", "move", file_ids=[SOURCE], target_parent_id=TARGET), key="move")
        assert await env.runner.run_once()
        held = await env.jobs.get(moved["job_id"])
        assert (held["state"], held["error"]["code"]) == ("waiting_retry", "CLOUD_PATH_BUSY")
        assert [call[0] for call in drive.writes] == ["rename"]


@pytest.mark.asyncio
async def test_preview_digest_and_revision_are_required_before_confirm(tmp_path):
    drive = DirectoryDrive()
    async with components(tmp_path / "directory.db", drive) as env:
        frozen = await preview(env, "delete", file_ids=[SOURCE])
        for key, body in [
            ("wrong-digest", {"expected_revision": frozen["revision"], "digest": "0" * 64}),
            ("wrong-revision", {"expected_revision": frozen["revision"] + 1, "digest": frozen["result"]["digest"]}),
        ]:
            error = await submit(env, "/" + frozen["job_id"] + "/confirm", body, key, expected=409)
            assert error["code"] == "REVISION_CONFLICT"
        assert drive.writes == []


@pytest.mark.asyncio
async def test_confirm_is_durable_when_server_reopens_before_dispatch(tmp_path):
    drive = DirectoryDrive()
    path = tmp_path / "directory.db"
    async with components(path, drive) as env:
        job = await confirm(env, await preview(env, "rename", file_ids=[SOURCE], name="Renamed"))
    async with components(path, drive) as env:
        assert await env.runner.run_once()
        assert (await env.jobs.get(job["job_id"]))["state"] == "succeeded"
        assert [call[0] for call in drive.writes] == ["rename"]
