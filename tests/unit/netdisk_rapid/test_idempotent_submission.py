from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import TaskStatus, TransferTaskPatch
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from tests.unit.netdisk_rapid.test_native_submit_recovery import make_service

pytestmark = pytest.mark.asyncio


def request(**overrides):
    return {
        "request_key": "media:op-1",
        "payload_digest": "digest-1",
        "provider_id": "pan123",
        "source_share_id": "synthetic-share",
        "source_entry_ref": "entry",
        "source_entry_path": "/entry",
        "password": "synthetic-password",
        "target_cid": "0",
        "target_type": "115_normal",
        "allow_ordinary_upload": False,
        **overrides,
    }


async def test_submission_reservation_survives_reopen(tmp_path):
    path = tmp_path / "rapid.db"
    first = PersistentNetdiskRapidStore(path)
    a = await first.reserve_submission("media:op-1", "digest-1", "task-a")
    reopened = PersistentNetdiskRapidStore(path)
    b = await reopened.reserve_submission("media:op-1", "digest-1", "task-b")
    assert a["task_id"] == b["task_id"] == "task-a"
    assert b["state"] == "reserved"
    with pytest.raises(NetdiskRapidError) as conflict:
        await reopened.reserve_submission("media:op-1", "different-digest", "task-c")
    assert conflict.value.code == "IDEMPOTENCY_CONFLICT"


@pytest.mark.parametrize("persistent", [True, False])
async def test_two_submitters_share_one_task_secret_and_enqueue(tmp_path, persistent):
    path = tmp_path / "rapid.db"
    first_store = PersistentNetdiskRapidStore(path) if persistent else AsyncInMemoryNetdiskRapidStore()
    second_store = PersistentNetdiskRapidStore(path) if persistent else first_store
    enqueued = []

    async def enqueue(task_id):
        enqueued.append(task_id)

    worker = SimpleNamespace(enqueue_task=enqueue)
    first, _ = make_service(first_store, worker=worker)
    second, credentials = make_service(second_store, worker=worker)
    a, b = await asyncio.gather(
        first.submit_native_entry_idempotent(**request()),
        second.submit_native_entry_idempotent(**request()),
        return_exceptions=True,
    )
    assert not isinstance(a, BaseException) and not isinstance(b, BaseException), (a, b)
    assert a.task_id == b.task_id
    row = await second.get_submission_by_key("media:op-1")
    assert row["state"] == "ready" and row["task_id"] == a.task_id
    assert enqueued == [a.task_id]
    task = await second_store.get_task(a.task_id)
    assert task.allow_ordinary_upload is False
    secret = await credentials.get_task_secret_by_owner(owner_type="task", owner_id=a.task_id, provider_id="pan123")
    assert secret is not None and secret.secret_ref == task.source_secret_ref
    assert task.source_password is None
    with pytest.raises(NetdiskRapidError) as conflict:
        await second.submit_native_entry_idempotent(**request(allow_ordinary_upload=True))
    assert conflict.value.code == "IDEMPOTENCY_CONFLICT"
    await first_store.update_task(a.task_id, TransferTaskPatch(status=TaskStatus.FAILED, error_code="RAPID_MISS"))
    replay = await second.submit_native_entry_idempotent(**request())
    assert replay.task_id == a.task_id
    assert (await second.get_submission_by_key("media:op-1"))["task_status"] == "failed"
    assert enqueued == [a.task_id]


async def test_reserved_submission_resumes_with_same_task_id_after_route_failure(tmp_path, monkeypatch):
    path = tmp_path / "rapid.db"
    store = PersistentNetdiskRapidStore(path)
    first, _ = make_service(store)
    original = first._snapshot_route

    async def interrupted(*args):
        await original(*args)
        raise RuntimeError("interrupted before finalization")

    monkeypatch.setattr(first, "_snapshot_route", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        await first.submit_native_entry_idempotent(**request())
    old = await first.get_submission_by_key("media:op-1")
    assert old["state"] == "reserved"
    assert await store.get_task(old["task_id"]) is None
    second, _ = make_service(PersistentNetdiskRapidStore(path))
    assert (await second.submit_native_entry_idempotent(**request())).task_id == old["task_id"]


async def test_definite_enqueue_rejection_remains_failed_on_replay(tmp_path):
    path = tmp_path / "rapid.db"

    async def reject(_):
        raise RuntimeError("not accepting")

    worker = SimpleNamespace(enqueue_task=reject)
    first, _ = make_service(PersistentNetdiskRapidStore(path), worker=worker)
    with pytest.raises(RuntimeError, match="not accepting"):
        await first.submit_native_entry_idempotent(**request())
    reopened = PersistentNetdiskRapidStore(path)
    second, credentials = make_service(reopened, worker=worker)
    replay = await second.submit_native_entry_idempotent(**request())
    task = await reopened.get_task(replay.task_id)
    assert (await second.get_submission_by_key("media:op-1"))["task_status"] == "failed"
    assert task.error_code == "TASK_SUBMIT_FAILED" and task.source_secret_ref is None
    assert await credentials.get_task_secret_by_owner(owner_type="task", owner_id=task.task_id, provider_id="pan123") is None
    assert await second.resume_pending_and_interrupted() == ()


async def test_ready_task_survives_crash_before_enqueue_and_recovers_once(tmp_path, monkeypatch):
    path = tmp_path / "rapid.db"
    first = PersistentNetdiskRapidStore(path)
    service, _ = make_service(first)
    complete = first.finalize_submission

    async def suspend(*args, **kwargs):
        await complete(*args, **kwargs)
        raise RuntimeError("process interrupted after commit")

    monkeypatch.setattr(first, "finalize_submission", suspend)
    with pytest.raises(RuntimeError, match="after commit"):
        await service.submit_native_entry_idempotent(**request())
    pending = await service.get_submission_by_key("media:op-1")
    restarted = PersistentNetdiskRapidStore(path)
    enqueued = set()

    async def enqueue(task_id):
        enqueued.add((task_id, 1))

    worker = SimpleNamespace(enqueue_task=enqueue, owns_run=lambda task_id, run_no: (task_id, run_no) in enqueued)
    service, credentials = make_service(restarted, worker=worker)
    assert await service.resume_pending_and_interrupted() == (pending["task_id"],)
    assert await service.resume_pending_and_interrupted() == ()
    task = await restarted.get_task(pending["task_id"])
    assert task.allow_ordinary_upload is False
    assert await credentials.get_task_secret_by_owner(owner_type="task", owner_id=task.task_id, provider_id="pan123") is not None


async def test_ready_task_with_missing_secret_fails_without_resubmission(tmp_path):
    path = tmp_path / "rapid.db"
    first = PersistentNetdiskRapidStore(path)
    service, credentials = make_service(first)
    pending = await service.submit_native_entry_idempotent(**request())
    task = await first.get_task(pending.task_id)
    await credentials.delete_task_secret(task.source_secret_ref)
    second, _ = make_service(PersistentNetdiskRapidStore(path))
    assert await second.resume_pending_and_interrupted() == ()
    replay = await second.submit_native_entry_idempotent(**request())
    old = await second.get_submission_by_key("media:op-1")
    assert replay.task_id == pending.task_id == old["task_id"]
    assert old["task_status"] == "failed" and old["error_code"] == "TASK_SECRET_UNAVAILABLE_AFTER_RESTART"


async def test_reservation_cancel_wins_without_creating_a_task(tmp_path, monkeypatch):
    path = tmp_path / "rapid.db"
    first = PersistentNetdiskRapidStore(path)
    service, _ = make_service(first)
    route = service._snapshot_route
    reserved = asyncio.Event()
    resume = asyncio.Event()

    async def pause(*args):
        reserved.set()
        await resume.wait()
        return await route(*args)

    monkeypatch.setattr(service, "_snapshot_route", pause)
    submit = asyncio.create_task(service.submit_native_entry_idempotent(**request()))
    await reserved.wait()
    other_store = PersistentNetdiskRapidStore(path)
    other, _ = make_service(other_store)
    try:
        assert (await other.cancel_submission_by_key("media:op-1"))["state"] == "cancelled"
    finally:
        resume.set()
        (outcome,) = await asyncio.gather(submit, return_exceptions=True)
    with pytest.raises(NetdiskRapidError) as cancelled:
        if isinstance(outcome, BaseException):
            raise outcome
    assert cancelled.value.code == "TASK_SUBMISSION_CANCELLED"
    row = await other.get_submission_by_key("media:op-1")
    assert row["state"] == "cancelled" and await other_store.get_task(row["task_id"]) is None
