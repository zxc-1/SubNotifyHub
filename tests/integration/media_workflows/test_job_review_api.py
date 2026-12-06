"""任务中心的两个人工入口：结果不明的任务可以立即重新核对，也可以由管理员确认「没做成」后结束任务、放开它占着的位置。"""

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from admin.routes_base import get_admin_user
from admin.routes_media_jobs import router
from application.usecases.media_workflows.jobs import JobCommands
from domain.media_workflows.models import CommandContext, JobCommand
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.events import timestamp
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore

pytestmark = pytest.mark.asyncio

_CONTEXT = CommandContext("system:test", "system", "request", "trace", "native:test")
_KINDS = frozenset({"directory.action"})
_UNKNOWN = "OPERATION_OUTCOME_UNKNOWN"


async def test_an_administrator_rechecks_now_or_confirms_an_unknown_operation_did_not_take_effect(tmp_path):
    path = tmp_path / "review.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    db = await Db.open(path)
    now = [1_000_000]
    jobs = JobStore(db, clock=lambda: now[0])
    receipts = ReceiptStore(db, jobs)
    app = FastAPI()
    app.state.media_workflows = SimpleNamespace(
        jobs=jobs,
        events=jobs.events,
        job_commands=JobCommands(jobs, IdempotencyStore(db, MediaSecretVault.open(path))),
        backend_instance_id="native:test",
        require_ready=lambda: None,
    )
    app.dependency_overrides[get_admin_user] = lambda: "tester"
    app.include_router(router)
    try:
        created = await jobs.create(JobCommand("directory.action", "binding", "lost-move", {}, 1, "library:default", _CONTEXT))
        claim = await jobs.claim("worker", now[0], 60_000)
        await jobs.checkpoint(claim, "entry:0", {"state": "running"})
        async with db.transaction() as tx:
            await receipts.prepare_in(tx, "lost-move", claim.job_id, "entry:0", "move", {"binding_id": None}, "digest")
        await receipts.mark_dispatched(claim, "lost-move")
        await receipts.mark_unknown(claim, "lost-move", _UNKNOWN)
        await jobs.transition(claim, "reconciling", code=_UNKNOWN)
        control = await jobs.claim_control("control", now[0], 60_000, external_kinds=_KINDS)
        await jobs.transition(control, "waiting_review", code=_UNKNOWN)

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            url = f"/api/media/jobs/{created.job_id}"
            job = (await client.get(url)).json()["data"]
            assert {name: job["actions"][name] for name in ("retry", "resume", "recheck", "mark_not_applied")} == {
                "retry": False,
                "resume": False,
                "recheck": True,
                "mark_not_applied": True,
            }
            assert job["available_at"] == timestamp(now[0] + 60_000)

            stale = await client.post(url + "/recheck", json={"expected_revision": job["revision"] + 1}, headers={"Idempotency-Key": "stale"})
            assert (stale.status_code, stale.json()["error"]["code"]) == (409, "REVISION_CONFLICT")
            recheck = await client.post(url + "/recheck", json={"expected_revision": job["revision"]}, headers={"Idempotency-Key": "recheck"})
            assert recheck.status_code == 202, recheck.text
            assert recheck.json()["data"]["state"] == "reconciling"
            assert (await client.get(url)).json()["data"]["available_at"] == timestamp(now[0])
            control = await jobs.claim_control("control", now[0], 60_000, external_kinds=_KINDS)
            assert control.job_id == created.job_id
            await jobs.transition(control, "waiting_review", code=_UNKNOWN)

            job = (await client.get(url)).json()["data"]
            blank = await client.post(url + "/mark-not-applied", json={"expected_revision": job["revision"]}, headers={"Idempotency-Key": "blank"})
            assert (blank.status_code, blank.json()["error"]["code"]) == (422, "VALIDATION_ERROR")
            body = {"expected_revision": job["revision"], "reason": "去 115 看过，文件没有移动"}
            marked = await client.post(url + "/mark-not-applied", json=body, headers={"Idempotency-Key": "mark"})
            assert marked.status_code == 202, marked.text
            assert marked.json()["data"]["state"] == "cancelled"
            again = await client.post(url + "/mark-not-applied", json=body, headers={"Idempotency-Key": "mark"})
            assert again.json()["data"] == marked.json()["data"]

            job = (await client.get(url)).json()["data"]
            assert (job["state"], job["error"]["code"], job["effects"]["unknown_operations"]) == ("cancelled", "MANUALLY_NOT_APPLIED", 0)
            assert not any(job["actions"].values())
            events = (await client.get(url + "/events", params={"code": "MANUALLY_NOT_APPLIED"})).json()["data"]["items"]
            assert [(event["event_type"], event["payload"]["message"]) for event in events] == [
                ("operation.updated", "去 115 看过，文件没有移动"),
                ("job.finished", "去 115 看过，文件没有移动"),
            ]
            late = await client.post(url + "/recheck", json={"expected_revision": job["revision"]}, headers={"Idempotency-Key": "late"})
            assert (late.status_code, late.json()["error"]["code"]) == (409, "INVALID_STATE")
    finally:
        await db.close()
