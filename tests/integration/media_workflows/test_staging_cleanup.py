"""转存和复制整理用完的暂存目录会删掉；里面还有东西、还可能有文件落进来、或者网盘删不了时留着。"""

from __future__ import annotations

from functools import partial

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, DirectoryPage
from integrations.media_workflows.pan115_receive import Pan115ReceiveAdapter
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.library.staging import StagingService
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from tests.integration.media_workflows.test_organization_recovery import _CONTEXT, _components, _preview, _setup
from tests.integration.media_workflows.test_subscription_crash_recovery import _parent_claim, _request
from tests.integration.media_workflows.test_subscription_pipeline import SubscriptionDrive
from tests.media_workflows_fake_drive import FakeDrive
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture
_EPISODE = {"e01": ("Show.S01E01.1080p.mkv", (1,))}


def _names(drive, parent_id):
    return sorted(entry.name for entry in drive.entries.values() if entry.parent_id == parent_id and entry.file_id != parent_id)


async def _instant(_seconds):
    return None


async def _one_transfer(strm_db, drive, *, now=None):
    from application.usecases.media_workflows.transfer_jobs import TransferCoordinator

    db, secrets, _ = strm_db
    jobs = JobStore(db) if now is None else JobStore(db, clock=lambda: now[0])
    receipts = ReceiptStore(db, jobs)
    transfers = TransferCoordinator(
        jobs, receipts, drive, secrets, StagingService(drive, jobs, receipts), receive_factory=partial(Pan115ReceiveAdapter, sleep=_instant)
    )
    registry = JobRegistry()
    transfers.register(registry)
    runner = JobRunner(jobs, registry, worker_id="worker", lease_ms=60_000, heartbeat_ms=1000)
    secret = await secrets.put({"share_code": "synthetic"}, purpose="share_access", owner_ref="library:default", created_at_ms=jobs.clock())
    parent = await _parent_claim(jobs, "subscription", 1, "1080p")
    request = _request(drive, secret, "e01", 1)
    (child,) = await transfers.submit(parent, (request,))
    return transfers, runner, request, child


async def _stage_id(transfers, request):
    return (await transfers.receipts.get(request.operation_key + ":stage"))["receipt"]["file_id"]


@pytest.mark.asyncio
async def test_a_transfer_removes_its_staging_folder_once_the_file_is_moved_out(strm_db):
    drive = SubscriptionDrive(_EPISODE)
    transfers, runner, request, child = await _one_transfer(strm_db, drive)
    assert await runner.run_once()
    job = await transfers.jobs.get(child)
    assert job["state"] == "succeeded", job
    assert job["result"]["staging_cleanup"] == {"state": "removed"}
    assert ("remove_empty_dir", "binding", await _stage_id(transfers, request), request.operation_key + ":stage") in drive.calls
    assert _names(drive, "root") == ["Show.S01E01.1080p.mkv"]


class _RejectedShare(SubscriptionDrive):
    async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
        self.calls.append(("receive", source_file_id))
        raise MediaWorkflowError("SHARE_ACCESS_REJECTED", "分享已经失效")


@pytest.mark.asyncio
async def test_a_rejected_receive_removes_its_empty_staging_folder_and_a_retry_fails_the_same_way(strm_db):
    drive = _RejectedShare(_EPISODE)
    transfers, runner, request, child = await _one_transfer(strm_db, drive)
    assert await runner.run_once()
    job = await transfers.jobs.get(child)
    assert (job["state"], job["error"]["code"]) == ("failed", "SHARE_ACCESS_REJECTED"), job
    assert job["result"]["staging_cleanup"] == {"state": "removed"}
    assert _names(drive, "root") == []

    await transfers.jobs.retry(child, job["revision"])
    assert await runner.run_once()
    again = await transfers.jobs.get(child)
    assert (again["state"], again["error"]["code"]) == ("failed", "SHARE_ACCESS_REJECTED"), again
    assert [call[0] for call in drive.calls].count("receive") == 1


@pytest.mark.asyncio
async def test_a_transfer_stopped_after_removing_its_staging_folder_finishes_on_retry(strm_db, monkeypatch):
    drive = SubscriptionDrive(_EPISODE)
    transfers, runner, request, child = await _one_transfer(strm_db, drive)
    original = transfers._record_verified

    async def interrupt(*args, **kwargs):
        monkeypatch.setattr(transfers, "_record_verified", original)
        raise RuntimeError("stopped after the staging folder was removed")

    monkeypatch.setattr(transfers, "_record_verified", interrupt)
    assert await runner.run_once()
    failed = await transfers.jobs.get(child)
    assert failed["state"] == "failed", failed
    assert _names(drive, "root") == ["Show.S01E01.1080p.mkv"]

    await transfers.jobs.retry(child, failed["revision"])
    assert await runner.run_once()
    job = await transfers.jobs.get(child)
    assert job["state"] == "succeeded", job
    assert job["result"]["target"]["parent_id"] == "root"
    assert job["result"]["staging_cleanup"] == {"state": "removed"}
    assert [call[0] for call in drive.calls].count("receive") == 1
    assert [call[0] for call in drive.calls].count("move") == 1


@pytest.mark.asyncio
async def test_a_transfer_already_satisfied_by_inventory_finishes_on_retry_after_stopping_past_its_staging_cleanup(strm_db, monkeypatch):
    from application.usecases.media_workflows.transfer_jobs import record_inventory_file

    drive = SubscriptionDrive(_EPISODE)
    transfers, runner, request, child = await _one_transfer(strm_db, drive)
    claim = await transfers.jobs.claim("earlier", transfers.jobs.clock(), 60_000)
    assert claim.job_id == child
    stage = await transfers.staging.ensure(claim, request.operation_key + ":stage", "binding", "root")
    await transfers.jobs.release_after_stop(claim)
    competitor = CloudEntry("binding", "other", "root", "Show.S01E01.2160p.Other.mkv", False, 5, "f" * 40, None, None)
    drive.add(competitor)
    async with transfers.db.transaction() as tx:
        await record_inventory_file(tx, competitor, request.candidate.evidence.episodes, transfers.jobs.clock())
    original = transfers._remove_stage

    async def interrupt(claim, request):
        monkeypatch.setattr(transfers, "_remove_stage", original)
        await original(claim, request)
        raise RuntimeError("stopped after the staging folder was removed")

    monkeypatch.setattr(transfers, "_remove_stage", interrupt)
    assert await runner.run_once()
    assert ("binding", stage.file_id) not in drive.entries
    failed = await transfers.jobs.get(child)
    assert failed["state"] == "failed", failed
    await transfers.jobs.retry(child, failed["revision"])
    assert await runner.run_once()
    job = await transfers.jobs.get(child)
    assert (job["state"], job["result"]["outcome"], job["result"]["staging_cleanup"]) == ("succeeded", "already_verified", {"state": "removed"}), job
    assert not [call for call in drive.calls if call[0] == "receive"]


class _CancelledAfterMove(SubscriptionDrive):
    """The job is cancelled right after the received file is moved into the target folder."""

    jobs = None
    child = None

    async def move(self, binding_id, file_id, parent_id, operation_key):
        moved = await super().move(binding_id, file_id, parent_id, operation_key)
        await self.jobs.cancel(self.child, (await self.jobs.get(self.child))["revision"])
        return moved


@pytest.mark.asyncio
async def test_a_cancel_during_cleanup_still_records_the_file_that_reached_the_target(strm_db):
    drive = _CancelledAfterMove(_EPISODE)
    transfers, runner, request, child = await _one_transfer(strm_db, drive)
    drive.jobs, drive.child = transfers.jobs, child
    for _ in range(3):
        await runner.run_once()
        if (await transfers.jobs.get(child))["state"] == "cancelled":
            break
    assert (await transfers.jobs.get(child))["state"] == "cancelled"
    recorded = await transfers.db.fetchall("SELECT file_id FROM mw_episode_files WHERE binding_id='binding'")
    assert [row["file_id"] for row in recorded] == [drive.sources["e01"].file_id]
    assert _names(drive, "root") == ["Show.S01E01.1080p.mkv", (await transfers.receipts.get(request.operation_key + ":stage"))["intent"]["name"]]


class _LeavesExtraFile(SubscriptionDrive):
    async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
        await super().receive_share_file(binding_id, share_code, receive_code, source_file_id, parent_id)
        self.add(CloudEntry(binding_id, "extra", parent_id, "readme.txt", False, 1, None, None, None))


class _CannotRemove(SubscriptionDrive):
    async def remove_empty_dir(self, binding_id, file_id, operation_key):
        self.calls.append(("remove_empty_dir", binding_id, file_id, operation_key))
        raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "当前网盘驱动缺少托管暂存目录归属证明")


class _NetworkDownOnRemove(SubscriptionDrive):
    async def remove_empty_dir(self, binding_id, file_id, operation_key):
        self.calls.append(("remove_empty_dir", binding_id, file_id, operation_key))
        raise OSError("connection reset")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("drive_type", "reason"),
    [(_LeavesExtraFile, "STAGING_DIRECTORY_NOT_EMPTY"), (_CannotRemove, "ACTION_NOT_SUPPORTED"), (_NetworkDownOnRemove, "UPSTREAM_ERROR")],
    ids=["not-empty", "unsupported", "network"],
)
async def test_a_staging_folder_that_still_holds_something_or_cannot_be_removed_is_kept(strm_db, drive_type, reason):
    drive = drive_type(_EPISODE)
    transfers, runner, request, child = await _one_transfer(strm_db, drive)
    assert await runner.run_once()
    job = await transfers.jobs.get(child)
    assert job["state"] == "succeeded", job
    assert job["result"]["staging_cleanup"] == {"state": "kept", "reason": reason}
    assert ("binding", await _stage_id(transfers, request)) in drive.entries


class _SlowShare(SubscriptionDrive):
    """The received file shows up in the staging folder only after a while."""

    async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
        await super().receive_share_file(binding_id, share_code, receive_code, source_file_id, parent_id)
        self.pages[binding_id, parent_id, None] = DirectoryPage((), None, True)


@pytest.mark.asyncio
async def test_a_staging_folder_stays_while_its_receive_is_unsettled_and_goes_once_the_file_is_moved_out(strm_db):
    now = [10_000]
    drive = _SlowShare(_EPISODE)
    transfers, runner, request, child = await _one_transfer(strm_db, drive, now=now)
    assert await runner.run_once()
    held = await transfers.jobs.get(child)
    assert held["state"] == "reconciling", held
    assert (await transfers.receipts.get(request.operation_key))["state"] == "unknown"
    assert not [call for call in drive.calls if call[0] == "remove_empty_dir"]
    assert ("binding", await _stage_id(transfers, request)) in drive.entries

    drive.pages.clear()
    for _ in range(4):
        now[0] += 5_000
        await runner.run_once()
        if (await transfers.jobs.get(child))["state"] == "succeeded":
            break
    job = await transfers.jobs.get(child)
    assert job["state"] == "succeeded", job
    assert job["result"]["staging_cleanup"] == {"state": "removed"}
    assert _names(drive, "root") == ["Show.S01E01.1080p.mkv"]


class _DeletingDrive(FakeDrive):
    """Deletes like 115 does: a file or an empty directory, never a directory that still holds something."""

    def __init__(self):
        super().__init__()
        self.lose_delete_reply = False

    async def delete(self, binding_id, file_id, operation_key):
        self.calls.append(("delete", binding_id, file_id, operation_key))
        if any(entry.parent_id == file_id and entry.file_id != file_id for entry in self.entries.values()):
            raise MediaWorkflowError("VALIDATION_ERROR", "请先逐项删除已经确认的目录内容")
        removed = self.entries.pop((binding_id, file_id))
        if self.lose_delete_reply:
            self.lose_delete_reply = False
            self.pages[binding_id, removed.parent_id, None] = MediaWorkflowError("UPSTREAM_ERROR", "listing unavailable", retryable=True)
            raise OSError("the delete reply was lost")


async def _copy_organization(tmp_path, drive, *, before_execute=None):
    path = tmp_path / "copy.db"
    await _setup(path, drive)
    db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
    plan_id = await _preview(jobs, runner, builder, operation_mode="copy")
    plan = await plans.get(plan_id)
    if before_execute is not None:
        before_execute()
    _, received = await confirmer.execute(_CONTEXT, "execute", plan_id, expected_revision=1, digest=plan["digest"])
    return db, jobs, runner, received["job_id"]


def _stages(drive):
    return [entry for entry in drive.entries.values() if entry.name.startswith("_mw_stage_")]


@pytest.mark.asyncio
async def test_a_copy_organization_removes_its_staging_folder_after_the_copy_is_moved_out(tmp_path):
    drive = _DeletingDrive()
    db, jobs, runner, job_id = await _copy_organization(tmp_path, drive)
    try:
        assert await runner.run_once()
        done = await jobs.get(job_id)
        assert done["state"] == "succeeded", done
        assert done["result"]["staging_cleanup"] == {"removed": 1, "kept": 0}
        assert done["effects"] == {"verified_files": 1, "committed_artifacts": 0, "unknown_operations": 0}
        assert _names(drive, "target") == ["Movie (2025)"] and not _stages(drive)
        assert (await drive.stat("binding", "movie")).parent_id == "source"
        removed = await db.fetchall("SELECT state,step_key FROM mw_operation_receipts WHERE kind='organization.remove_stage'")
        assert [(row["state"], row["step_key"]) for row in removed] == [("confirmed", "stage_cleanup")]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_a_staging_folder_delete_whose_reply_is_lost_is_read_back_before_the_organization_ends(tmp_path):
    drive = _DeletingDrive()
    drive.lose_delete_reply = True
    db, jobs, runner, job_id = await _copy_organization(tmp_path, drive)
    try:
        assert await runner.run_once()
        held = await jobs.get(job_id)
        assert (held["state"], held["error"]["code"]) == ("reconciling", "OPERATION_OUTCOME_UNKNOWN"), held
        assert held["effects"]["unknown_operations"] == 1
        drive.pages.clear()
        for _ in range(3):
            await runner.run_once()
            if (await jobs.get(job_id))["state"] == "succeeded":
                break
        done = await jobs.get(job_id)
        assert done["state"] == "succeeded", done
        assert done["result"]["staging_cleanup"] == {"removed": 1, "kept": 0}
        assert len([call for call in drive.calls if call[0] == "delete"]) == 1 and not _stages(drive)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_a_staging_folder_that_still_holds_the_copy_is_kept_when_the_final_move_fails(tmp_path):
    drive = _DeletingDrive()
    taken = CloudEntry("binding", "taken", "target", "Movie (2025)", False, 9, None, None, None)
    db, jobs, runner, job_id = await _copy_organization(tmp_path, drive, before_execute=lambda: drive.add(taken))
    try:
        assert await runner.run_once()
        done = await jobs.get(job_id)
        assert done["state"] == "failed", done
        assert done["result"]["staging_cleanup"] == {"removed": 0, "kept": 1}
        (stage,) = _stages(drive)
        assert _names(drive, stage.file_id) == ["Movie (2025).mkv"]
        assert not [call for call in drive.calls if call[0] == "delete"]
    finally:
        await db.close()


class _RenamesStageAfterMove(_DeletingDrive):
    """Someone renames the staging folder right after the copy has left it."""

    async def move(self, binding_id, file_id, parent_id, operation_key):
        source = self.entries[binding_id, file_id].parent_id
        moved = await super().move(binding_id, file_id, parent_id, operation_key)
        folder = self.entries[binding_id, source]
        if folder.name.startswith("_mw_stage_"):
            self.add(CloudEntry(binding_id, folder.file_id, folder.parent_id, "Mine", True, 0, None, None, None))
        return moved


@pytest.mark.asyncio
async def test_a_staging_folder_changed_after_the_copy_left_it_is_kept(tmp_path):
    drive = _RenamesStageAfterMove()
    db, jobs, runner, job_id = await _copy_organization(tmp_path, drive)
    try:
        assert await runner.run_once()
        done = await jobs.get(job_id)
        assert done["state"] == "succeeded", done
        assert done["result"]["staging_cleanup"] == {"removed": 0, "kept": 1}
        assert _names(drive, "target") == ["Mine", "Movie (2025)"]
        assert not [call for call in drive.calls if call[0] == "delete"]
    finally:
        await db.close()


class _UnreadableStageAfterMove(_DeletingDrive):
    """The staging folder cannot be read for a while right after the copy has left it."""

    def __init__(self):
        super().__init__()
        self.moved = False

    async def move(self, binding_id, file_id, parent_id, operation_key):
        moved = await super().move(binding_id, file_id, parent_id, operation_key)
        self.moved = True
        return moved

    async def stat(self, binding_id, file_id):
        entry = self.entries.get((binding_id, file_id))
        if self.moved and entry is not None and entry.name.startswith("_mw_stage_"):
            raise MediaWorkflowError("UPSTREAM_ERROR", "temporarily unavailable", retryable=True)
        return await super().stat(binding_id, file_id)


@pytest.mark.asyncio
async def test_a_staging_folder_that_cannot_be_read_is_kept_without_failing_the_organization(tmp_path):
    drive = _UnreadableStageAfterMove()
    db, jobs, runner, job_id = await _copy_organization(tmp_path, drive)
    try:
        assert await runner.run_once()
        done = await jobs.get(job_id)
        assert done["state"] == "succeeded", done
        assert done["result"]["staging_cleanup"] == {"removed": 0, "kept": 1}
        assert len(_stages(drive)) == 1 and not [call for call in drive.calls if call[0] == "delete"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_a_drive_that_cannot_delete_keeps_the_staging_folder_without_failing_the_organization(tmp_path):
    drive = FakeDrive()
    db, jobs, runner, job_id = await _copy_organization(tmp_path, drive)
    try:
        assert await runner.run_once()
        done = await jobs.get(job_id)
        assert done["state"] == "succeeded", done
        assert done["result"]["staging_cleanup"] == {"removed": 0, "kept": 1}
        assert len(_stages(drive)) == 1
    finally:
        await db.close()
