import logging

import httpx
import pytest

from domain.media_workflows.acquisition import SourceCandidate, TransferRequest
from domain.media_workflows.models import CommandContext, JobCommand, MediaEvidence
from integrations.media_workflows.pan115_drive import Pan115Drive, _SdkClient
from integrations.media_workflows.pan115_receive import Pan115ReceiveAdapter
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.library.staging import StagingService
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.library import LibraryStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "message", "expected_state", "expected_code"),
    [
        pytest.param(200, "分享访问码错误，请重新输入", "failed", "SHARE_ACCESS_REJECTED", id="bad-code"),
        pytest.param(200, "提取码校验超时", "unknown", "OPERATION_OUTCOME_UNKNOWN", id="uncertain-business-response"),
        pytest.param(503, "分享访问码错误", "unknown", "OPERATION_OUTCOME_UNKNOWN", id="http-error"),
        pytest.param(None, "reply lost", "unknown", "OPERATION_OUTCOME_UNKNOWN", id="read-timeout"),
    ],
)
async def test_receive_reconciles_late_output_without_resending_after_reopen(tmp_path, caplog, capsys, status, message, expected_state, expected_code):
    caplog.set_level(logging.INFO)
    credential = {"share_code": "fixture-share-id", "receive_code": "fixture-access-code"}
    private_detail = "fixture-upstream-detail"
    stage_row = target_row = None
    receive_calls = 0

    def respond(req):
        nonlocal stage_row, receive_calls
        if req.url.params.get("ac") == "get_user_aq":
            return httpx.Response(200, json={"state": True, "data": {"user_id": 123}})
        if req.url.path == "/files/add":
            form = httpx.QueryParams(req.content.decode())
            stage_row = {"cid": "300", "pid": form["pid"], "n": form["cname"]}
            return httpx.Response(200, json={"state": True, "cid": "300"})
        if req.url.path == "/files/get_info":
            file_id = req.url.params["file_id"]
            row = {"300": stage_row, "88": target_row}[file_id]
            assert row is not None
            return httpx.Response(200, json={"state": True, "data": [row]})
        if req.url.path == "/files":
            parent = req.url.params["cid"]
            row = {"0": stage_row, "300": target_row}[parent]
            rows = [row] if row else []
            return httpx.Response(200, json={"state": True, "path": [{"cid": parent}], "count": len(rows), "offset": 0, "data": rows})
        assert (req.method, req.url.path) == ("POST", "/share/receive")
        assert dict(httpx.QueryParams(req.content.decode())) == {**credential, "file_id": "77", "cid": "300"}
        receive_calls += 1
        if status is None:
            raise httpx.ReadTimeout(private_detail, request=req)
        return httpx.Response(status, json={"state": False, "error": message, "detail": private_detail, "echo": credential})

    def open_drive(db, jobs):
        return Pan115Drive(
            LibraryStore(db, jobs),
            cookie_reader=lambda: "UID=123_A1_1; CID=fixture; SEID=fixture",
            client_factory=lambda cookie: _SdkClient(cookie, transport=httpx.MockTransport(respond)),
            min_interval_seconds=0,
        )

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    jobs = JobStore(db)
    drive = open_drive(db, jobs)
    try:
        binding = (await drive.verify_default_binding()).binding_id
        secrets = SecretsStore(db, vault)
        secret_ref = await secrets.put(credential, purpose="share_access", owner_ref="library:default", created_at_ms=jobs.clock())
        await jobs.create(
            JobCommand("plan.execute", "test", "receive", {}, 1, "library:default", CommandContext("system:test", "system", "req", "trace", "native:test"))
        )
        claim = await jobs.claim("worker", jobs.clock(), 60_000)
        receipts = ReceiptStore(db, jobs)
        stage = await StagingService(drive, jobs, receipts).ensure(claim, "test:stage", binding, "0")
        request = TransferRequest(
            "test:receive",
            SourceCandidate(
                "entry", "pan115", {"file_id": "77", "name": "Movie.mkv"}, secret_ref, MediaEvidence("Movie", None, (), {}, 0.0, ()), 123, "a" * 40, ()
            ),
            binding,
            stage.file_id,
            "library:default",
        )
        adapter = Pan115ReceiveAdapter(drive, jobs, receipts, secrets, claim)
        result = await adapter.ensure_submitted(request)
        assert (result.state, result.error_code) == (expected_state, expected_code)
        assert await adapter.reconcile(request.operation_key) == result
        assert receive_calls == 1
        await jobs.transition(claim, "reconciling")
    finally:
        await drive.close()
        await db.close()

    db = await Db.open(path)
    jobs = JobStore(db)
    drive = open_drive(db, jobs)
    try:
        claim = await jobs.claim_control("control", jobs.clock(), 60_000)
        receipts = ReceiptStore(db, jobs)
        adapter = Pan115ReceiveAdapter(drive, jobs, receipts, SecretsStore(db, vault), claim)
        stored = await receipts.get(request.operation_key)
        assert stored["state"] == ("rejected" if expected_state == "failed" else "unknown")
        assert stored["receipt"] == {"error_code": expected_code}
        assert await adapter.ensure_submitted(request) == result
        target_row = {"fid": "88", "cid": stage.file_id, "n": "Movie.mkv", "s": 123, "sha": "a" * 40}
        recovered = await adapter.reconcile(request.operation_key)
        if expected_state == "failed":
            assert recovered == result
        else:
            assert recovered.state == "verified" and recovered.target.file_id == "88"
        assert receive_calls == 1
        events = [dict(row) for row in await db.fetchall("SELECT * FROM mw_job_events WHERE operation_key=?", (request.operation_key,))]
        assert expected_code in [event["code"] for event in events]
        out, err = capsys.readouterr()
        exposed = f"{result!r}{recovered!r}{stored!r}{events!r}{caplog.text}{out}{err}"
        for value in (*credential.values(), private_detail, message):
            assert value not in exposed
    finally:
        await drive.close()
        await db.close()
