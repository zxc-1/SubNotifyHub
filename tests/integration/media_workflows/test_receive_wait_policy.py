import asyncio

import pytest

from domain.media_workflows.models import CloudEntry, CommandContext, JobCommand, MediaEvidence, SourceCandidate, TransferRequest
from integrations.media_workflows.pan115_receive import Pan115ReceiveAdapter
from services.media_workflows.library.staging import StagingService
from tests.media_workflows_fake_drive import FakeDrive

pytestmark = pytest.mark.asyncio


async def test_accepted_receive_wait_is_frozen_and_resumes_without_resending(media_client):
    runtime = media_client.runtime
    now, sends, waits = [runtime.jobs.clock()], [], []
    runtime.jobs.clock = lambda: now[0]
    async with runtime.db.transaction() as tx:
        config = await runtime.config.update_in(tx, 1, {"pan115": {"transfer_wait_multiplier": 2, "transfer_wait_max": 4}}, "test")
        await tx.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES ('binding','pan115','p','fixture','verified',0)"
        )
    secret = await runtime.secrets.put({"share_code": "fixture", "receive_code": ""}, purpose="share_access", owner_ref="library:default", created_at_ms=now[0])

    class Drive(FakeDrive):
        async def receive_share_file(self, binding, code, password, source, parent):
            sends.append(parent)

    drive = Drive()
    created = await runtime.jobs.create(
        JobCommand("plan.execute", "wait", "wait", {}, config["revision"], "library:default", CommandContext("test", "system", "r", "t", "b"))
    )
    claim = await runtime.jobs.claim("worker", now[0], 60_000)
    stage = await StagingService(drive, runtime.jobs, runtime.receipts).ensure(claim, "stage", "binding", "0")
    candidate = SourceCandidate(
        "entry", "pan115", {"file_id": "origin", "name": "Movie.mkv"}, secret, MediaEvidence("Movie", None, (), {}, 1, ()), 12, None, ()
    )
    request = TransferRequest("receive", candidate, "binding", stage.file_id, "library:default")

    async def interrupted(seconds):
        waits.append(seconds)
        now[0] += 1000
        raise asyncio.CancelledError

    adapter = Pan115ReceiveAdapter(drive, runtime.jobs, runtime.receipts, runtime.secrets, claim, sleep=interrupted)
    with pytest.raises(asyncio.CancelledError):
        await adapter.ensure_submitted(request)
    async with runtime.db.transaction() as tx:
        await runtime.config.update_in(tx, config["revision"], {"pan115": {"transfer_wait_multiplier": 10, "transfer_wait_max": 120}}, "test")
    await runtime.jobs.transition(claim, "reconciling")
    claim = await runtime.jobs.claim_control("restart", now[0], 60_000)

    async def finish(seconds):
        waits.append(seconds)
        now[0] += round(seconds * 1000)
        drive.add(CloudEntry("binding", "saved", stage.file_id, "Movie.mkv", False, 12, None, None, None))

    adapter = Pan115ReceiveAdapter(drive, runtime.jobs, runtime.receipts, runtime.secrets, claim, sleep=finish)
    receipt = await adapter.ensure_submitted(request)
    assert receipt.state == "verified"
    assert waits == [4, 3]
    assert sends == [stage.file_id]
    assert (await runtime.jobs.get(created.job_id))["attempt_no"] == 1
