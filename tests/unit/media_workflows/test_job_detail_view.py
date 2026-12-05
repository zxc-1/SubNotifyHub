"""Job detail views the task center shows: failure reasons, closed steps, step labels, cancel marks and counts."""

import json

import pytest

from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from tests.unit.media_workflows.test_jobs import command

pytestmark = pytest.mark.asyncio


async def _store(tmp_path, now=100):
    path = tmp_path / "jobs.db"
    await apply_migrations(path)
    return await JobStore.open(path, clock=lambda: now)


async def _finish_each(store, outcomes):
    """Claim every queued job once and finish it with the state its dedupe key names; claim order follows random job IDs."""
    ids = {}
    for key in outcomes:
        ids[(await store.create(command(key))).job_id] = key
    for _ in outcomes:
        claim = await store.claim("worker", 100, 1000)
        await store.finish(claim, outcomes[ids[claim.job_id]], {})
    return {key: job_id for job_id, key in ids.items()}


async def test_failed_and_partial_jobs_without_a_code_still_report_a_reason(tmp_path):
    store = await _store(tmp_path)
    try:
        ids = await _finish_each(store, {"failed": "failed", "partial_success": "partial_success", "succeeded": "succeeded"})
        assert (await store.get(ids["failed"]))["error"] == {"code": "JOB_FAILED", "message": "任务失败，没有记录具体原因"}
        assert (await store.get(ids["partial_success"]))["error"] == {"code": "JOB_PARTIAL_SUCCESS", "message": "任务部分完成，没有记录具体原因"}
        assert (await store.get(ids["succeeded"]))["error"] is None
        history = {entry["job_id"]: entry["error_code"] for entry in (await store.queue_health(owner_key="library:default"))["recent_history"]}
        assert history == {ids["failed"]: "JOB_FAILED", ids["partial_success"]: "JOB_PARTIAL_SUCCESS", ids["succeeded"]: None}
    finally:
        await store.close()


async def test_parents_keep_their_own_fallback_code_for_children_that_recorded_no_reason(tmp_path):
    """子任务失败却没记错误码时，父任务照旧用自己的兜底码（这里是订阅入库的 SCAN_INCOMPLETE）；
    任务中心给这个子任务显示的占位码不能顶替它。子任务记了错误码的，父任务照旧沿用。"""
    from application.usecases.media_workflows.subscription_library import SubscriptionLibrary

    store = await _store(tmp_path)
    try:
        ids = await _finish_each(store, {"failed": "failed", "partial_success": "partial_success"})
        recorded = (await store.create(command("recorded"))).job_id
        claim = await store.claim("worker", 100, 1000)
        await store.transition(claim, "failed", {}, expected_state="running", code="UPSTREAM_ERROR")
        library = SubscriptionLibrary(store._db, store, None)
        for key, job_id in ids.items():
            view = await store.get(job_id)
            assert view["error"]["code"] == {"failed": "JOB_FAILED", "partial_success": "JOB_PARTIAL_SUCCESS"}[key]
            assert library._dependency(view).code == "SCAN_INCOMPLETE", key
        assert library._dependency(await store.get(recorded)).code == "UPSTREAM_ERROR"
    finally:
        await store.close()


async def test_finished_jobs_show_their_open_steps_closed_but_keep_stored_states(tmp_path):
    store = await _store(tmp_path)
    try:
        outcomes = {"succeeded": "succeeded", "failed": "failed", "partial": "partial_success"}
        ids = {}
        for key in outcomes:
            ids[(await store.create(command(key))).job_id] = key
        for _ in outcomes:
            claim = await store.claim("worker", 100, 1000)
            await store.checkpoint(claim, "work", {"state": "running"})
            await store.checkpoint(claim, "later", {"state": "pending"})
            await store.checkpoint(claim, "done", {"state": "confirmed"})
            await store.finish(claim, outcomes[ids[claim.job_id]], {})
        shown = {"succeeded": "confirmed", "failed": "failed", "partial": "failed"}
        for job_id, key in ids.items():
            steps = {step["key"]: step["state"] for step in (await store.get(job_id))["steps"]}
            assert steps == {"work": shown[key], "later": "skipped", "done": "confirmed"}, (key, steps)
            # 存库的状态不动：重试时 checkpoint_in 和各处理程序按存库的状态决定要不要重做
            stored = await store._db.fetchall("SELECT step_key,state FROM mw_job_steps WHERE job_id=?", (job_id,))
            assert {row[0]: row[1] for row in stored} == {"work": "running", "later": "pending", "done": "confirmed"}
    finally:
        await store.close()


async def test_open_step_states_close_by_receipt_first_then_by_the_job_outcome():
    from services.media_workflows.stores.job_views import closed_step_state

    assert closed_step_state("running", "running", []) == "running"
    assert closed_step_state("waiting", "waiting_review", ["rejected"]) == "waiting"
    assert closed_step_state("unknown", "failed", []) == "unknown"
    assert closed_step_state("running", "partial_success", ["confirmed"]) == "confirmed"
    assert closed_step_state("running", "succeeded", ["confirmed", "rejected"]) == "failed"
    assert closed_step_state("running", "succeeded", ["prepared"]) == "confirmed"
    assert closed_step_state("waiting", "failed", []) == "failed"
    assert closed_step_state("running", "cancelled", []) == "skipped"
    assert closed_step_state("running", "cancelled", ["prepared"]) == "skipped"
    assert closed_step_state("running", "cancelled", ["confirmed", "dispatched"]) == "unknown"
    assert closed_step_state("waiting", "cancelled", ["unknown"]) == "unknown"
    assert closed_step_state("pending", "succeeded", []) == "skipped"


async def test_steps_progress_and_progress_events_carry_a_chinese_label_and_keep_their_keys(tmp_path):
    store = await _store(tmp_path)
    try:
        job_id = (await store.create(command("labels"))).job_id
        claim = await store.claim("worker", 100, 1000)
        await store.checkpoint(claim, "maintenance_targets", {"state": "confirmed", "processed": 1, "total": 1})
        await store.checkpoint(claim, "maintenance:job:op", {"phase": "prepared", "label": "清空回收站：账号一"})
        view = await store.get(job_id)
        assert [(step["key"], step["label"]) for step in view["steps"]] == [
            ("maintenance_targets", "准备维护目标"),
            ("maintenance:job:op", "清空回收站：账号一"),
        ]
        assert (view["progress"]["phase"], view["progress"]["label"]) == ("maintenance:job:op", "清空回收站：账号一")
        events = [event for event in await store.events.list(job_id=job_id) if event["step_key"]]
        assert [(event["payload"]["progress"]["phase"], event["payload"]["progress"]["label"]) for event in events] == [
            ("maintenance_targets", "准备维护目标"),
            ("maintenance:job:op", "清空回收站：账号一"),
        ]
    finally:
        await store.close()


async def test_reasons_the_job_engine_records_and_the_retry_event_read_in_chinese(tmp_path):
    """任务引擎自己记的原因（超时、处理程序出错等）和重试事件是给人看的，写中文；错误码不变。"""
    expected = {
        "TASK_TIMEOUT": "任务执行超过了时间上限",
        "OPERATION_OUTCOME_UNKNOWN": "已发出的操作结果不明，需要核对",
        "JOB_HANDLER_UNAVAILABLE": "这类任务没有可用的处理程序",
        "JOB_HANDLER_FAILED": "任务处理程序出错",
    }
    store = await _store(tmp_path)
    try:
        ids = {(await store.create(command(code))).job_id: code for code in expected}
        for _ in expected:
            claim = await store.claim("worker", 100, 1000)
            await store.transition(claim, "failed", {}, expected_state="running", code=ids[claim.job_id])
        for job_id, code in ids.items():
            assert (await store.get(job_id))["error"] == {"code": code, "message": expected[code]}
        job_id = next(iter(ids))
        await store.retry(job_id, (await store.get(job_id))["revision"])
        retried = [event for event in await store.events.list(job_id=job_id) if event["event_type"] == "job.updated"][-1]
        assert retried["payload"]["message"] == "已安排重新执行"
    finally:
        await store.close()


async def test_steps_that_count_nothing_report_processed_as_null(tmp_path):
    """没计数的步骤存的是 processed=0（列的默认值），详情、进度和事件都给 null；计过数的照常给数，0 也照给。"""
    store = await _store(tmp_path)
    try:
        job_id = (await store.create(command("counts"))).job_id
        claim = await store.claim("worker", 100, 1000)
        await store.checkpoint(claim, "counted", {"processed": 3, "total": 10, "unit": "files"})
        await store.checkpoint(claim, "counted", {"state": "confirmed"})
        await store.checkpoint(claim, "empty", {"processed": 0, "unit": "files"})
        await store.checkpoint(claim, "legacy_preview", {"state": "confirmed", "report_ref": "ref"})
        view = await store.get(job_id)
        assert {step["key"]: (step["processed"], step["total"]) for step in view["steps"]} == {
            "counted": (3, 10),
            "empty": (0, None),
            "legacy_preview": (None, None),
        }
        assert (view["progress"]["phase"], view["progress"]["processed"]) == ("legacy_preview", None)
        events = [event["payload"]["progress"] for event in await store.events.list(job_id=job_id) if event["step_key"]]
        assert [(progress["phase"], progress["processed"]) for progress in events] == [
            ("counted", 3),
            ("counted", 3),
            ("empty", 0),
            ("legacy_preview", None),
        ]
    finally:
        await store.close()


async def test_counted_steps_keep_their_count_and_unit_after_a_status_only_checkpoint(tmp_path):
    """计过数的步骤之后只报状态（例如只写游标），照样给数和单位：计过 0 的给 0，不是 null；处理程序自己写的字段原样保留。"""
    store = await _store(tmp_path)
    try:
        job_id = (await store.create(command("recount"))).job_id
        claim = await store.claim("worker", 100, 1000)
        await store.checkpoint(claim, "empty", {"processed": 0, "unit": "files"})
        await store.checkpoint(claim, "empty", {"state": "waiting", "cursor": "next"})
        await store.checkpoint(claim, "counted", {"processed": 3, "unit": "files"})
        await store.checkpoint(claim, "counted", {"state": "waiting"})
        view = await store.get(job_id)
        assert {step["key"]: step["processed"] for step in view["steps"]} == {"empty": 0, "counted": 3}
        assert (view["progress"]["phase"], view["progress"]["processed"], view["progress"]["unit"]) == ("counted", 3, "files")
        events = [event["payload"]["progress"] for event in await store.events.list(job_id=job_id) if event["step_key"]]
        assert [(progress["phase"], progress["processed"], progress["unit"]) for progress in events] == [
            ("empty", 0, "files"),
            ("empty", 0, "files"),
            ("counted", 3, "files"),
            ("counted", 3, "files"),
        ]
        stored = await store._db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='empty'", (job_id,))
        assert json.loads(stored[0])["cursor"] == "next"
    finally:
        await store.close()
