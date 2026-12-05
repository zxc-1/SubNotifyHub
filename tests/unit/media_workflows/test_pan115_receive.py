import pytest

from domain.media_workflows.models import CloudEntry


def test_empty_observation_after_dispatch_is_unknown():
    from services.media_workflows.library.verification import classify_receive_observation

    assert classify_receive_observation(dispatched=True, matches=(), expected_size=1024, expected_sha1="a" * 40) == "unknown"


def test_receive_requires_unique_content_evidence():
    from services.media_workflows.library.verification import classify_receive_observation

    good = CloudEntry("binding", "target", "stage", "Film.mkv", False, 1024, "a" * 40, None, None)
    for matches, size, sha1, expected in (
        ((good,), 1024, "a" * 40, "verified"),
        ((good,), 100, "a" * 40, "unknown"),
        ((good,), 1024, "b" * 40, "unknown"),
        ((good, good), 1024, "a" * 40, "unknown"),
        ((good,), None, None, "unknown"),
    ):
        assert classify_receive_observation(dispatched=True, matches=matches, expected_size=size, expected_sha1=sha1) == expected


@pytest.mark.asyncio
async def test_staging_mkdir_lost_reply_is_reconciled_once(tmp_path):
    from domain.media_workflows.errors import MediaWorkflowError
    from domain.media_workflows.models import CommandContext, JobCommand
    from services.media_workflows.db import Db
    from services.media_workflows.library.staging import StagingService
    from services.media_workflows.migrations import apply_migrations
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.receipts import ReceiptStore
    from tests.media_workflows_fake_drive import FakeDrive

    class LostResponse(FakeDrive):
        async def mkdir(self, *args):
            await super().mkdir(*args)
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "lost mkdir response")

    path = tmp_path / "stage.db"
    await apply_migrations(path)
    db = await Db.open(path)
    drive = LostResponse()
    try:
        await db.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES ('binding','pan115','p','env','verified',0)"
        )
        jobs = JobStore(db)
        await jobs.create(
            JobCommand(
                "plan.execute",
                "receive",
                "receive",
                {},
                1,
                "library:default",
                CommandContext("system:test", "system", "req", "trace", "native:test"),
            )
        )
        claim = await jobs.claim("worker", jobs.clock(), 60_000)
        service = StagingService(drive, jobs, ReceiptStore(db, jobs))
        first = await service.ensure(claim, "staging:test", "binding", "0")
        assert first.is_dir and first.file_id != "0"
        assert await service.ensure(claim, "staging:test", "binding", "0") == first
        assert [call[0] for call in drive.calls].count("mkdir") == 1
        receipt = await service.receipts.get("staging:test")
        assert receipt["state"] == "confirmed" and receipt["receipt"]["file_id"] == first.file_id
    finally:
        await db.close()
