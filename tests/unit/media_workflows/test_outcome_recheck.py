"""停下来等核实的任务会自己再核对：结果不明多久就至少等多久，从 1 分钟起、最长 1 小时一次；子任务核实完父任务马上接着走。"""

import pytest
import pytest_asyncio

from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore

pytestmark = pytest.mark.asyncio

_CONTEXT = CommandContext("admin:test", "admin_api", "request", "trace", "native:test")
_KINDS = frozenset({"directory.action", "subscription.run"})
_UNKNOWN = "OPERATION_OUTCOME_UNKNOWN"


@pytest_asyncio.fixture
async def store(tmp_path):
    path = tmp_path / "recheck.db"
    await apply_migrations(path)
    db = await Db.open(path)
    now = [1_000_000]
    jobs = JobStore(db, clock=lambda: now[0])
    try:
        yield jobs, ReceiptStore(db, jobs), now
    finally:
        await db.close()


async def _unknown_write(jobs, receipts, now, *, kind="directory.action", key="write", parent=None):
    """A claimed job whose one write came back without an answer, now waiting to be checked."""
    receipt = await jobs.create(JobCommand(kind, key, key, {}, 1, "library:default", _CONTEXT, parent_job_id=parent))
    claim = await jobs.claim("worker", now[0], 60_000)
    assert claim.job_id == receipt.job_id
    await jobs.checkpoint(claim, "entry:0", {"state": "running"})
    async with receipts.db.transaction() as tx:
        await receipts.prepare_in(tx, key, claim.job_id, "entry:0", "move", {"binding_id": None}, "digest")
    await receipts.mark_dispatched(claim, key)
    await receipts.mark_unknown(claim, key, _UNKNOWN)
    await jobs.transition(claim, "reconciling", code=_UNKNOWN)
    return receipt.job_id


async def _park(jobs, now, job_id):
    """Run one control check that still cannot see the outcome."""
    claim = await jobs.claim_control("control", now[0], 60_000, external_kinds=_KINDS)
    assert claim is not None and claim.job_id == job_id
    await jobs.transition(claim, "waiting_review", code=_UNKNOWN)
    return await jobs.get(job_id)


async def test_a_job_held_on_an_unknown_outcome_rechecks_after_growing_waits(store):
    jobs, receipts, now = store
    start = now[0]
    job_id = await _unknown_write(jobs, receipts, now)
    assert (await jobs.get(job_id))["available_at_ms"] == start
    parked = await _park(jobs, now, job_id)
    assert (parked["state"], parked["available_at_ms"]) == ("waiting_review", start + 60_000)

    waits = []
    for _ in range(9):
        due = (await jobs.get(job_id))["available_at_ms"]
        now[0] = due - 1
        assert await jobs.claim_control("early", now[0], 60_000, external_kinds=_KINDS) is None
        now[0] = due
        parked = await _park(jobs, now, job_id)
        assert parked["error"]["code"] == _UNKNOWN
        waits.append(parked["available_at_ms"] - due)
    assert waits == [60_000, 120_000, 240_000, 480_000, 960_000, 1_920_000, 3_600_000, 3_600_000, 3_600_000]


async def test_only_reviews_waiting_on_an_unknown_outcome_of_a_checkable_kind_are_rechecked(store):
    jobs, receipts, now = store
    unknown = await _unknown_write(jobs, receipts, now)
    await _park(jobs, now, unknown)
    other = await _unknown_write(jobs, receipts, now, kind="telegram.command", key="sent")
    claim = await jobs.claim_control("control", now[0], 60_000)
    assert claim.job_id == other
    await jobs.transition(claim, "waiting_review", code=_UNKNOWN)
    reviewed = await jobs.create(JobCommand("directory.action", "analysis", "analysis", {}, 1, "library:default", _CONTEXT))
    claim = await jobs.claim("worker", now[0], 60_000)
    assert claim.job_id == reviewed.job_id
    await jobs.transition(claim, "waiting_review", code="ANALYSIS_REVIEW_REQUIRED")

    now[0] += 3_600_000
    assert await jobs.claim_control("no-kinds", now[0], 60_000) is None
    claim = await jobs.claim_control("control", now[0], 60_000, external_kinds=_KINDS)
    assert claim is not None and claim.job_id == unknown
    assert await jobs.claim_control("again", now[0], 60_000, external_kinds=_KINDS) is None


async def test_a_long_unknown_reconciliation_polls_no_sooner_than_it_has_been_unknown(store):
    jobs, receipts, now = store
    start = now[0]
    job_id = await _unknown_write(jobs, receipts, now)
    claim = await jobs.claim_control("control", now[0], 60_000, external_kinds=_KINDS)
    await jobs.transition(claim, "reconciling", available_at_ms=now[0] + 5_000, code=_UNKNOWN)
    assert (await jobs.get(job_id))["available_at_ms"] == start + 5_000

    now[0] = start + 90_000
    claim = await jobs.claim_control("control", now[0], 60_000, external_kinds=_KINDS)
    await jobs.transition(claim, "reconciling", available_at_ms=now[0] + 5_000, code=_UNKNOWN)
    assert (await jobs.get(job_id))["available_at_ms"] == now[0] + 90_000

    now[0] = start + 5 * 3_600_000
    claim = await jobs.claim_control("control", now[0], 60_000, external_kinds=_KINDS)
    await jobs.transition(claim, "reconciling", available_at_ms=now[0] + 5_000, code=_UNKNOWN)
    assert (await jobs.get(job_id))["available_at_ms"] == now[0] + 3_600_000


async def test_a_parent_waiting_on_its_child_moves_on_as_soon_as_the_child_is_settled(store):
    jobs, receipts, now = store
    parent = await jobs.create(JobCommand("subscription.run", "sub", "sub", {}, 1, "library:default", _CONTEXT))
    claim = await jobs.claim("parent", now[0], 60_000)
    assert claim.job_id == parent.job_id
    child = await _unknown_write(jobs, receipts, now, parent=parent.job_id)
    await jobs.transition(claim, "waiting_review", code=_UNKNOWN)
    view = await jobs.get(parent.job_id)
    # The parent's own wait follows its child's unknown outcome.
    assert view["available_at_ms"] == now[0] + 60_000

    now[0] += 10_000
    control = await jobs.claim_control("control", now[0], 60_000, external_kinds=_KINDS)
    assert control.job_id == child
    await receipts.confirm(control, "write", {"entry": {"file_id": "moved"}})
    await jobs.transition(control, "queued")
    assert (await jobs.get(parent.job_id))["available_at_ms"] == now[0]
    woken = await jobs.claim_control("control", now[0], 60_000, external_kinds=_KINDS)
    assert woken is not None and woken.job_id == parent.job_id
    assert (await jobs.get(parent.job_id))["state"] == "reconciling"


async def test_recheck_now_hands_a_held_job_straight_back_to_its_control_check(store):
    from domain.media_workflows.errors import MediaWorkflowError

    jobs, receipts, now = store
    job_id = await _unknown_write(jobs, receipts, now)
    parked = await _park(jobs, now, job_id)
    assert parked["actions"]["recheck"] and parked["actions"]["mark_not_applied"] and not parked["actions"]["resume"]
    with pytest.raises(MediaWorkflowError) as stale:
        await jobs.recheck(job_id, parked["revision"] - 1)
    assert stale.value.code == "REVISION_CONFLICT"
    receipt = await jobs.recheck(job_id, parked["revision"], context=_CONTEXT)
    view = await jobs.get(job_id)
    assert (receipt.state, view["state"], view["available_at_ms"], view["error"]["code"]) == ("reconciling", "reconciling", now[0], _UNKNOWN)
    claim = await jobs.claim_control("control", now[0], 60_000, external_kinds=_KINDS)
    assert claim is not None and claim.job_id == job_id
    assert not (await jobs.get(job_id))["actions"]["recheck"]
    await jobs.transition(claim, "waiting_review", code=_UNKNOWN)

    other = await jobs.create(JobCommand("directory.action", "queued", "queued", {}, 1, "library:default", _CONTEXT))
    with pytest.raises(MediaWorkflowError) as idle:
        await jobs.recheck(other.job_id, other.revision)
    assert idle.value.code == "INVALID_STATE"


async def test_marking_the_unknown_operations_not_applied_ends_the_job_and_frees_its_paths(store):
    import json

    from domain.media_workflows.errors import MediaWorkflowError

    jobs, receipts, now = store
    job_id = await _unknown_write(jobs, receipts, now)
    parked = await _park(jobs, now, job_id)
    with pytest.raises(MediaWorkflowError) as blank:
        await jobs.mark_not_applied(job_id, parked["revision"], "  ")
    assert blank.value.code == "VALIDATION_ERROR"
    receipt = await jobs.mark_not_applied(job_id, parked["revision"], "去 115 看过，文件还在原来的目录", context=_CONTEXT)
    view = await jobs.get(job_id)
    assert (receipt.state, view["state"], view["error"]["code"]) == ("cancelled", "cancelled", "MANUALLY_NOT_APPLIED")
    assert view["effects"]["unknown_operations"] == 0
    assert not any(view["actions"].values())
    row = await receipts.get("write")
    assert row["state"] == "rejected"
    assert row["receipt"] == {"error_code": "MANUALLY_NOT_APPLIED", "resolved_by": "admin:test", "reason": "去 115 看过，文件还在原来的目录"}
    events = await receipts.db.fetchall("SELECT event_type,code,payload_json FROM mw_job_events WHERE job_id=? ORDER BY event_id", (job_id,))
    marked = [json.loads(event["payload_json"]) for event in events if event["event_type"] == "operation.updated" and event["code"] == "MANUALLY_NOT_APPLIED"]
    assert marked == [{"state": "rejected", "outcome": "not_applied", "message": "去 115 看过，文件还在原来的目录"}]
    with pytest.raises(MediaWorkflowError) as finished:
        await jobs.mark_not_applied(job_id, view["revision"], "再点一次")
    assert finished.value.code == "INVALID_STATE"


async def test_a_job_with_unfinished_children_or_nothing_unknown_cannot_be_marked(store):
    from domain.media_workflows.errors import MediaWorkflowError

    jobs, receipts, now = store
    parent = await jobs.create(JobCommand("subscription.run", "sub", "sub", {}, 1, "library:default", _CONTEXT))
    claim = await jobs.claim("parent", now[0], 60_000)
    await jobs.checkpoint(claim, "acquire", {"state": "running"})
    async with receipts.db.transaction() as tx:
        await receipts.prepare_in(tx, "unlock", claim.job_id, "acquire", "resource.unlock", {"cost": 1}, "digest")
    await receipts.mark_dispatched(claim, "unlock")
    await receipts.mark_unknown(claim, "unlock", _UNKNOWN)
    child = await _unknown_write(jobs, receipts, now, parent=parent.job_id)
    await jobs.transition(claim, "waiting_review", code=_UNKNOWN)
    view = await jobs.get(parent.job_id)
    with pytest.raises(MediaWorkflowError) as open_child:
        await jobs.mark_not_applied(parent.job_id, view["revision"], "放弃")
    assert open_child.value.code == "INVALID_STATE"
    assert (await receipts.get("unlock"))["state"] == "unknown"
    # The parent can still be rechecked; it is offered for marking once the child itself is settled.
    assert view["actions"]["recheck"] and not view["actions"]["mark_not_applied"]
    parked = await _park(jobs, now, child)
    await jobs.mark_not_applied(child, parked["revision"], "没做成", context=_CONTEXT)
    view = await jobs.get(parent.job_id)
    assert view["actions"]["recheck"] and view["actions"]["mark_not_applied"]

    settled = await jobs.create(JobCommand("directory.action", "review", "review", {}, 1, "library:default", _CONTEXT))
    claim = await jobs.claim("worker", now[0], 60_000)
    assert claim.job_id == settled.job_id
    await jobs.transition(claim, "waiting_review", code="ANALYSIS_REVIEW_REQUIRED")
    view = await jobs.get(settled.job_id)
    assert not view["actions"]["mark_not_applied"] and not view["actions"]["recheck"]
    with pytest.raises(MediaWorkflowError) as nothing:
        await jobs.mark_not_applied(settled.job_id, view["revision"], "放弃")
    assert nothing.value.code == "INVALID_STATE"


async def test_an_strm_task_review_past_its_time_budget_comes_back_as_a_timeout(store):
    jobs, _, now = store
    kinds = _KINDS | {"strm.task"}
    task = await jobs.create(JobCommand("strm.task", "task", "task", {"task_timeout_seconds": 60}, 1, "library:default", _CONTEXT))
    claim = await jobs.claim("worker", now[0], 60_000)
    assert claim.job_id == task.job_id
    await jobs.transition(claim, "waiting_review", code="ANALYSIS_REVIEW_REQUIRED")
    now[0] += 59_999
    assert await jobs.claim_control("early", now[0], 60_000, external_kinds=kinds) is None
    now[0] += 1
    claim = await jobs.claim_control("control", now[0], 60_000, external_kinds=kinds)
    assert claim is not None and claim.job_id == task.job_id
    view = await jobs.get(task.job_id)
    assert (view["state"], view["error"]["code"]) == ("reconciling", "TASK_TIMEOUT")


async def test_marking_a_child_not_applied_wakes_its_waiting_parent(store):
    jobs, receipts, now = store
    parent = await jobs.create(JobCommand("subscription.run", "sub", "sub", {}, 1, "library:default", _CONTEXT))
    claim = await jobs.claim("parent", now[0], 60_000)
    child = await _unknown_write(jobs, receipts, now, parent=parent.job_id)
    await jobs.transition(claim, "waiting_review", code=_UNKNOWN)
    parked = await _park(jobs, now, child)
    now[0] += 1_000
    await jobs.mark_not_applied(child, parked["revision"], "没做成", context=_CONTEXT)
    assert (await jobs.get(parent.job_id))["available_at_ms"] == now[0]
