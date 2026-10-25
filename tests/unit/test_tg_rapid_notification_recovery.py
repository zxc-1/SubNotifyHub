from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI

from bootstrap.lifecycle_hooks import _init_netdisk_rapid_runtime
from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskRecord
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_views import task_view
from tg_bot.features.rapid import service

pytestmark = pytest.mark.asyncio


def _task() -> TransferTaskRecord:
    now = datetime.now(UTC)
    return TransferTaskRecord(
        "recovered-task",
        "provider_share_entry",
        "quark_share",
        "quark:share:file",
        "/original.bin",
        "115_normal",
        "12345",
        TransferMode.TARGET_HASH_RAPID,
        MaterialMode.STRICT_RAPID,
        SourceStage.NATIVE,
        TaskStatus.SUCCESS,
        now,
        now,
    )


class _Facade:
    def __init__(self, store):
        self.task_service = SimpleNamespace(store=store)

    async def get_task(self, task_id):
        return task_view(await self.task_service.store.get_task(task_id))

    async def get_batch(self, batch_id):
        record = await self.task_service.store.get_batch(batch_id)
        return SimpleNamespace(status=record.status.value, total_count=record.total_count, success_count=record.success_count, batch_id=record.batch_id)


async def test_same_run_notification_is_not_reopened_after_delivery(monkeypatch, tmp_path):
    from tg_bot.features.rapid.notifications import deliver_notification, prepare_notification

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.create_task(_task())
    ctx = service.RapidTaskNotificationContext(chat_id=1001, task_id="recovered-task")
    settings = SimpleNamespace(TG_BOT_TOKEN="synthetic-bot")
    ticket = await prepare_notification(_Facade(store), settings, "task", ctx)
    send = AsyncMock(return_value=123)
    await deliver_notification(ticket, send, 1001, "completed")
    again = await prepare_notification(_Facade(store), settings, "task", ctx)

    assert again.record["phase"] == "delivered"


async def test_retry_notification_does_not_share_previous_run_sending_claim(tmp_path):
    from services.netdisk_rapid.models import TransferTaskPatch
    from tg_bot.features.rapid.notifications import prepare_notification

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.create_task(_task())
    ctx = service.RapidTaskNotificationContext(chat_id=1001, task_id="recovered-task")
    settings = SimpleNamespace(TG_BOT_TOKEN="synthetic-bot")
    first = await prepare_notification(_Facade(store), settings, "task", ctx)
    await first.store._put("tg_rapid_notification", first.key, {**first.record, "phase": "sending"})
    await store.update_task("recovered-task", TransferTaskPatch(status=TaskStatus.PENDING, increment_run_no=True))
    retry = await prepare_notification(_Facade(store), settings, "task", ctx)

    assert retry.key != first.key
    assert retry.record["phase"] == "pending"


@pytest.mark.parametrize("kind", ["batch", "multi"])
async def test_directory_and_multifile_notification_resume_without_duplicate(monkeypatch, tmp_path, kind):
    from services.netdisk_rapid.models import BatchExpansionStatus, BatchStatus, BatchTaskRecord

    path = tmp_path / "runtime.db"
    original = PersistentNetdiskRapidStore(path)
    settings = SimpleNamespace(TG_BOT_TOKEN="synthetic-bot", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_INBOUND_ENABLED=True)
    monkeypatch.setattr(service, "get_settings", lambda: settings)
    service.set_rapid_facade_provider(lambda: _Facade(original))

    async def before_restart(coro, **kwargs):
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", before_restart)
    if kind == "batch":
        now = datetime.now(UTC)
        batch = BatchTaskRecord(
            "recovered-batch", BatchStatus.SUCCESS, BatchExpansionStatus.COMPLETED, "115_normal", "12345", "/batch", now, now, total_count=2, success_count=2
        )
        await original.create_batch(batch)
        await service.schedule_rapid_batch_terminal_notification(1001, batch.batch_id, target_label="test")
    else:
        await original.create_task(_task())
        await original.create_task(replace(_task(), task_id="recovered-task-2"))
        await service.schedule_rapid_multi_task_terminal_notification(1001, ["recovered-task", "recovered-task-2"], target_label="test")
    service.set_rapid_facade_provider(lambda: _Facade(PersistentNetdiskRapidStore(path)))

    async def after_restart(coro, **kwargs):
        await coro

    monkeypatch.setattr(service, "spawn_bg_task", after_restart)
    sent = AsyncMock(return_value=234)
    monkeypatch.setattr(service, "tg_send_message_once", sent)
    try:
        await service.resume_rapid_terminal_notifications()
        await service.resume_rapid_terminal_notifications()
        assert sent.await_count == 1
        assert sent.call_args.args[0] == 1001
        assert "共 2" in sent.call_args.args[1]
        rows = await PersistentNetdiskRapidStore(path)._list_kind("tg_rapid_notification")
        assert rows[0][1]["phase"] == "delivered"
    finally:
        service.set_rapid_facade_provider(None)


async def test_competing_sqlite_watchers_send_one_receipt(tmp_path):
    import asyncio

    from tg_bot.features.rapid.notifications import deliver_notification, prepare_notification

    path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(path)
    await store.create_task(_task())
    context = service.RapidTaskNotificationContext(chat_id=1001, task_id="recovered-task")
    settings = SimpleNamespace(TG_BOT_TOKEN="synthetic-bot")
    a = await prepare_notification(_Facade(store), settings, "task", context)
    b = await prepare_notification(_Facade(PersistentNetdiskRapidStore(path)), settings, "task", context)
    sent = AsyncMock(return_value=456)
    await asyncio.gather(deliver_notification(a, sent, 1001, "done"), deliver_notification(b, sent, 1001, "done"))
    assert sent.await_count == 1


async def test_recovery_ignores_previous_run_and_uses_current_notification(monkeypatch, tmp_path):
    from services.netdisk_rapid.models import TransferTaskPatch

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.create_task(_task())
    service.set_rapid_facade_provider(lambda: _Facade(store))
    monkeypatch.setattr(
        service, "get_settings", lambda: SimpleNamespace(TG_BOT_TOKEN="synthetic-bot", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_INBOUND_ENABLED=True)
    )

    async def before_restart(coro, **kwargs):
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", before_restart)
    await service.schedule_rapid_task_terminal_notification_for_id(1001, "recovered-task")
    await store.update_task("recovered-task", TransferTaskPatch(status=TaskStatus.SUCCESS, increment_run_no=True))
    await service.schedule_rapid_task_terminal_notification_for_id(1001, "recovered-task")

    async def after_restart(coro, **kwargs):
        await coro

    monkeypatch.setattr(service, "spawn_bg_task", after_restart)
    sent = AsyncMock(return_value=456)
    monkeypatch.setattr(service, "tg_send_message_once", sent)
    try:
        await service.resume_rapid_terminal_notifications()
        assert sent.await_count == 1
        rows = await store._list_kind("tg_rapid_notification")
        assert sorted(row["phase"] for _, row in rows) == ["delivered", "superseded"]
    finally:
        service.set_rapid_facade_provider(None)


@pytest.mark.parametrize("kind", ["task", "multi"])
async def test_interrupted_upload_notification_follows_automatic_resume(monkeypatch, tmp_path, kind):
    from services.netdisk_rapid.models import TransferTaskPatch
    from services.netdisk_rapid.task_service import NetdiskRapidTaskService

    path = tmp_path / "runtime.db"
    original = PersistentNetdiskRapidStore(path)
    await original.create_task(replace(_task(), status=TaskStatus.UPLOADING, route_mode="native_only"))
    if kind == "multi":
        await original.create_task(replace(_task(), task_id="finished-task"))
    service.set_rapid_facade_provider(lambda: _Facade(original))
    monkeypatch.setattr(
        service, "get_settings", lambda: SimpleNamespace(TG_BOT_TOKEN="synthetic-bot", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_INBOUND_ENABLED=True)
    )

    async def before_restart(coro, **kwargs):
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", before_restart)
    if kind == "task":
        await service.schedule_rapid_task_terminal_notification_for_id(1001, "recovered-task")
    else:
        await service.schedule_rapid_multi_task_terminal_notification(1001, ["recovered-task", "finished-task"])
    reopened = PersistentNetdiskRapidStore(path)
    task_service = NetdiskRapidTaskService(store=reopened)
    task_service.native_only = True
    # Two real recovery transitions must keep the original notification context.
    for _ in range(2):
        assert await task_service.resume_pending_and_interrupted() == ("recovered-task",)
        await reopened.update_task("recovered-task", TransferTaskPatch(status=TaskStatus.UPLOADING))
    await reopened.update_task("recovered-task", TransferTaskPatch(status=TaskStatus.SUCCESS))
    service.set_rapid_facade_provider(lambda: _Facade(reopened))

    async def after_restart(coro, **kwargs):
        await coro

    monkeypatch.setattr(service, "spawn_bg_task", after_restart)
    sent = AsyncMock(return_value=678)
    monkeypatch.setattr(service, "tg_send_message_once", sent)
    try:
        await service.resume_rapid_terminal_notifications()
        await service.resume_rapid_terminal_notifications()
        assert sent.await_count == 1
        assert sent.call_args.args[0] == 1001
        rows = await reopened._list_kind("tg_rapid_notification")
        assert sorted(row["phase"] for _, row in rows) == ["delivered", "superseded"]
        delivered = next(row for _, row in rows if row["phase"] == "delivered")
        assert delivered["run"] == ("3" if kind == "task" else "3,1")
    finally:
        service.set_rapid_facade_provider(None)


async def test_notification_does_not_follow_a_retry_then_automatic_resume(monkeypatch, tmp_path):
    from services.netdisk_rapid.models import TransferAttemptRecord, TransferTaskPatch
    from services.netdisk_rapid.task_service import NetdiskRapidTaskService

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.create_task(replace(_task(), status=TaskStatus.UPLOADING, route_mode="native_only"))
    service.set_rapid_facade_provider(lambda: _Facade(store))
    monkeypatch.setattr(
        service, "get_settings", lambda: SimpleNamespace(TG_BOT_TOKEN="synthetic-bot", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_INBOUND_ENABLED=True)
    )

    async def before_restart(coro, **kwargs):
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", before_restart)
    await service.schedule_rapid_task_terminal_notification_for_id(1001, "recovered-task")
    await store.update_task("recovered-task", TransferTaskPatch(status=TaskStatus.UPLOADING, increment_run_no=True))
    await store.append_attempt("recovered-task", TransferAttemptRecord(TransferMode.REJECT, phase="retry", run_no=2))
    task_service = NetdiskRapidTaskService(store=store)
    task_service.native_only = True
    await task_service.resume_pending_and_interrupted()
    await store.update_task("recovered-task", TransferTaskPatch(status=TaskStatus.SUCCESS))

    async def after_restart(coro, **kwargs):
        await coro

    monkeypatch.setattr(service, "spawn_bg_task", after_restart)
    sent = AsyncMock(return_value=789)
    monkeypatch.setattr(service, "tg_send_message_once", sent)
    try:
        await service.resume_rapid_terminal_notifications()
        assert sent.await_count == 0
        rows = await store._list_kind("tg_rapid_notification")
        assert [row["phase"] for _, row in rows] == ["superseded"]
    finally:
        service.set_rapid_facade_provider(None)


async def test_notification_does_not_follow_retry_committed_before_attempt_log(monkeypatch, tmp_path):
    from services.netdisk_rapid.models import TransferTaskPatch
    from services.netdisk_rapid.task_service import NetdiskRapidTaskService

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.create_task(replace(_task(), status=TaskStatus.FAILED, route_mode="native_only"))
    service.set_rapid_facade_provider(lambda: _Facade(store))
    monkeypatch.setattr(
        service, "get_settings", lambda: SimpleNamespace(TG_BOT_TOKEN="synthetic-bot", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_INBOUND_ENABLED=True)
    )

    async def before_restart(coro, **kwargs):
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", before_restart)
    await service.schedule_rapid_task_terminal_notification_for_id(1001, "recovered-task")
    # Model a crash after retry's durable run change and before its attempt append.
    await store.compare_and_update_task(await store.get_task("recovered-task"), TransferTaskPatch(status=TaskStatus.PENDING, increment_run_no=True))
    task_service = NetdiskRapidTaskService(store=store)
    task_service.native_only = True
    await task_service.resume_pending_and_interrupted()
    await store.update_task("recovered-task", TransferTaskPatch(status=TaskStatus.SUCCESS))

    async def after_restart(coro, **kwargs):
        await coro

    monkeypatch.setattr(service, "spawn_bg_task", after_restart)
    sent = AsyncMock(return_value=789)
    monkeypatch.setattr(service, "tg_send_message_once", sent)
    try:
        await service.resume_rapid_terminal_notifications()
        assert sent.await_count == 0
        rows = await store._list_kind("tg_rapid_notification")
        assert [row["phase"] for _, row in rows] == ["superseded"]
    finally:
        service.set_rapid_facade_provider(None)


async def test_automatic_resume_notification_survives_crash_before_attempt_append(monkeypatch, tmp_path):
    import asyncio

    from services.netdisk_rapid.models import TransferTaskPatch
    from services.netdisk_rapid.task_service import NetdiskRapidTaskService

    path = tmp_path / "runtime.db"
    original = PersistentNetdiskRapidStore(path)
    await original.create_task(replace(_task(), status=TaskStatus.UPLOADING, route_mode="native_only"))
    service.set_rapid_facade_provider(lambda: _Facade(original))
    monkeypatch.setattr(
        service, "get_settings", lambda: SimpleNamespace(TG_BOT_TOKEN="synthetic-bot", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_INBOUND_ENABLED=True)
    )

    async def before_restart(coro, **kwargs):
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", before_restart)
    await service.schedule_rapid_task_terminal_notification_for_id(1001, "recovered-task")

    class InterruptedAttemptStore(PersistentNetdiskRapidStore):
        async def append_attempt(self, task_id, attempt):
            raise asyncio.CancelledError()

    task_service = NetdiskRapidTaskService(store=InterruptedAttemptStore(path))
    task_service.native_only = True
    with pytest.raises(asyncio.CancelledError):
        await task_service.resume_pending_and_interrupted()
    reopened = PersistentNetdiskRapidStore(path)
    assert (await reopened.get_task("recovered-task")).run_no == 2
    assert await reopened.list_attempts("recovered-task") == ()
    await reopened.update_task("recovered-task", TransferTaskPatch(status=TaskStatus.SUCCESS))
    service.set_rapid_facade_provider(lambda: _Facade(reopened))

    async def after_restart(coro, **kwargs):
        await coro

    monkeypatch.setattr(service, "spawn_bg_task", after_restart)
    sent = AsyncMock(return_value=890)
    monkeypatch.setattr(service, "tg_send_message_once", sent)
    try:
        await service.resume_rapid_terminal_notifications()
        await service.resume_rapid_terminal_notifications()
        assert sent.await_count == 1
    finally:
        service.set_rapid_facade_provider(None)


@pytest.mark.parametrize("phase", ["delivered", "unknown", "sending"])
async def test_automatic_resume_never_reopens_a_sent_or_uncertain_notification(monkeypatch, tmp_path, phase):
    from services.netdisk_rapid.models import TransferTaskPatch
    from services.netdisk_rapid.task_service import NetdiskRapidTaskService
    from tg_bot.features.rapid.notifications import prepare_notification

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.create_task(replace(_task(), status=TaskStatus.UPLOADING, route_mode="native_only"))
    settings = SimpleNamespace(TG_BOT_TOKEN="synthetic-bot", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_INBOUND_ENABLED=True)
    service.set_rapid_facade_provider(lambda: _Facade(store))
    monkeypatch.setattr(service, "get_settings", lambda: settings)
    ticket = await prepare_notification(_Facade(store), settings, "task", service.RapidTaskNotificationContext(chat_id=1001, task_id="recovered-task"))
    await ticket.store._put("tg_rapid_notification", ticket.key, {**ticket.record, "phase": phase, "message_id": 123 if phase == "delivered" else None})
    task_service = NetdiskRapidTaskService(store=store)
    task_service.native_only = True
    await task_service.resume_pending_and_interrupted()
    await store.update_task("recovered-task", TransferTaskPatch(status=TaskStatus.SUCCESS))

    async def after_restart(coro, **kwargs):
        await coro

    monkeypatch.setattr(service, "spawn_bg_task", after_restart)
    sent = AsyncMock(return_value=789)
    monkeypatch.setattr(service, "tg_send_message_once", sent)
    try:
        await service.resume_rapid_terminal_notifications()
        await service.resume_rapid_terminal_notifications()
        assert sent.await_count == 0
        rows = await store._list_kind("tg_rapid_notification")
        assert [row["phase"] for _, row in rows] == ["unknown" if phase == "sending" else phase]
    finally:
        service.set_rapid_facade_provider(None)


async def test_live_notification_does_not_send_after_bot_switch(monkeypatch, tmp_path):
    from tg_bot.features.rapid.notifications import prepare_notification

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.create_task(_task())
    facade = _Facade(store)
    first = SimpleNamespace(TG_BOT_TOKEN="bot-A", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_INBOUND_ENABLED=True)
    ticket = await prepare_notification(facade, first, "task", service.RapidTaskNotificationContext(chat_id=1001, task_id="recovered-task"))
    monkeypatch.setattr(service, "get_settings", lambda: SimpleNamespace(TG_BOT_TOKEN="bot-B", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_INBOUND_ENABLED=True))
    sent = AsyncMock(return_value=123)
    monkeypatch.setattr(service, "tg_send_message_once", sent)
    await service.watch_rapid_task_terminal_state(
        service.RapidTaskNotificationContext(chat_id=1001, task_id="recovered-task"), facade=facade, notification_ticket=ticket
    )
    assert sent.await_count == 0
    assert (await store._get("tg_rapid_notification", ticket.key))["phase"] == "pending"


async def test_configured_group_receipt_can_resume_with_allowed_users(monkeypatch, tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.create_task(_task())
    service.set_rapid_facade_provider(lambda: _Facade(store))
    monkeypatch.setattr(
        service,
        "get_settings",
        lambda: SimpleNamespace(TG_BOT_TOKEN="synthetic-bot", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_ALLOWED_CHAT_IDS=[-1009], TG_BOT_INBOUND_ENABLED=True),
    )

    async def before_restart(coro, **kwargs):
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", before_restart)
    await service.schedule_rapid_task_terminal_notification_for_id(-1009, "recovered-task")

    async def after_restart(coro, **kwargs):
        await coro

    monkeypatch.setattr(service, "spawn_bg_task", after_restart)
    sent = AsyncMock(return_value=345)
    monkeypatch.setattr(service, "tg_send_message_once", sent)
    try:
        await service.resume_rapid_terminal_notifications()
        assert sent.await_count == 1
        assert sent.call_args.args[0] == -1009
        assert sent.call_args.kwargs["token"] == "synthetic-bot"
    finally:
        service.set_rapid_facade_provider(None)


async def test_notification_context_is_saved_before_background_dispatch(monkeypatch, tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    facade = _Facade(store)
    service.set_rapid_facade_provider(lambda: facade)

    async def capture(coro, **kwargs):
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", capture)
    try:
        await service.schedule_rapid_task_terminal_notification(1001, service.RapidSubmitOutcome(ok=True, task_id="recovered-task", provider="quark_share"))
        rows = await store._list_kind("tg_rapid_notification")
        assert len(rows) == 1
        assert rows[0][1]["context"]["chat_id"] == 1001
        assert rows[0][1]["context"]["task_id"] == "recovered-task"
        assert rows[0][1]["phase"] == "pending"
    finally:
        service.set_rapid_facade_provider(None)


@pytest.mark.parametrize("receipt", [88, None])
async def test_bootstrap_resumes_notification_once_using_reopened_sqlite(monkeypatch, tmp_path, receipt):
    path = tmp_path / "runtime.db"
    original = PersistentNetdiskRapidStore(path)
    await original.create_task(_task())
    settings = SimpleNamespace(TG_BOT_TOKEN="synthetic-bot", TG_BOT_ALLOWED_USER_IDS=[1001], TG_BOT_ALLOWED_CHAT_IDS=[], TG_BOT_INBOUND_ENABLED=True)
    monkeypatch.setattr(service, "get_settings", lambda: settings)
    service.set_rapid_facade_provider(lambda: _Facade(original))

    async def before_restart(coro, **kwargs):
        coro.close()

    monkeypatch.setattr(service, "spawn_bg_task", before_restart)
    await service.schedule_rapid_task_terminal_notification(
        1001, service.RapidSubmitOutcome(ok=True, task_id="recovered-task", target_label="test"), file_name="original.bin"
    )
    service.set_rapid_facade_provider(None)

    async def after_restart(coro, **kwargs):
        await coro

    monkeypatch.setattr(service, "spawn_bg_task", after_restart)
    sent = AsyncMock(return_value=receipt)
    monkeypatch.setattr(service, "tg_send_message_once", sent)

    class Factory:
        async def startup(self, app, **kwargs):
            runtime = SimpleNamespace(facade=_Facade(PersistentNetdiskRapidStore(path)))
            app.state.netdisk_rapid = runtime
            return runtime

    try:
        bag = SimpleNamespace(settings=settings, netdisk_rapid_factory=Factory(), task_registry=None)
        await _init_netdisk_rapid_runtime(FastAPI(), bag)
        assert sent.await_count == 1
        assert sent.call_args.args[0] == 1001
        assert "哈希秒传" in sent.call_args.args[1]
        assert "original.bin" in sent.call_args.args[1]
        rows = await PersistentNetdiskRapidStore(path)._list_kind("tg_rapid_notification")
        assert rows[0][1]["phase"] == ("delivered" if receipt else "unknown")
        await _init_netdisk_rapid_runtime(FastAPI(), bag)
        assert sent.await_count == 1
    finally:
        service.set_rapid_facade_provider(None)
