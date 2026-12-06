from types import SimpleNamespace

import httpx
import pytest

from domain.media_workflows.delivery import DeliveryEvent
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext
from integrations.media_workflows.postprocess import EmbyRefreshAdapter
from notifier.tracked_delivery import TrackedDelivery
from ports.notification_delivery import ChannelReceipt, NotificationContent
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.events import EventStore

pytestmark = pytest.mark.asyncio


async def seed(store, *, size=1, kind="notify", extra=None):
    async with store.db.transaction() as tx:
        event = await store.events.append_in(
            tx,
            "strm.changed",
            context=CommandContext("admin", "admin_api", "r", "t", "native:test"),
            owner_key="library:default",
            payload={"counts": {"changed": size}},
            now_ms=1000,
        )
        kwargs = dict(source_event_id=event["event_id"], owner_key="library:default", kind=kind, payload={"size": size, **(extra or {})})
        first = await store.enqueue_in(tx, **kwargs)
        assert await store.enqueue_in(tx, **kwargs) == first
        return first


def preparation(sender):
    def prepare(event):
        return sender.prepare(NotificationContent(event.event_id, "", "a" * event.payload["size"]), sender.snapshot())

    return prepare


async def test_rate_limited_part_is_resent_automatically_to_the_recorded_destination(tmp_path):
    from services.media_workflows.jobs.delivery import OutboxDispatcher
    from services.media_workflows.stores.outbox import OutboxStore

    dbpath = tmp_path / "m.db"
    await apply_migrations(dbpath)
    db = await Db.open(dbpath)
    now = [1000]
    calls = []

    async def send(method, **kwargs):
        calls.append((kwargs["json_payload"]["chat_id"], kwargs["json_payload"]["text"]))
        if len(calls) == 2:
            return {"ok": False, "error_code": 429, "parameters": {"retry_after": 5}}
        return {"ok": True, "result": {"message_id": len(calls)}}

    config = SimpleNamespace(NOTIFIER_TYPES="telegram", TG_BOT_TOKEN="fixture-token", TG_CHAT_ID="-100123456")
    sender = TrackedDelivery(lambda: config, call=send)
    store = OutboxStore(db, events=EventStore(db), prepare=preparation(sender), clock=lambda: now[0])
    dispatcher = OutboxDispatcher(store, sender.send_part)
    try:
        event = await seed(store, size=2500)
        assert await dispatcher.run_once(1000) == 1
        assert await dispatcher.run_once(1000) == 1
        view = await store.get(event, "library:default")
        # 被限流的分段排回队里自动重发：等够 Telegram 给的 5 秒，也不早于 30 秒的起步间隔；等待期间没有手动操作
        assert (view["state"], view["error"], view["actions"]) == ("pending", {"code": "TELEGRAM_429"}, {"retry": False, "resend": False})
        assert [p["state"] for p in view["parts"]] == ["sent", "pending"]
        assert "-100123456" not in str(view) and "fixture-token" not in str(view) and "a" * 200 not in str(view)
        assert not await dispatcher.run_once(30999)
        now[0] = 31000
        assert await dispatcher.run_once(31000) == 1
        final = await store.get(event, "library:default")
        assert (final["state"], final["error"]) == ("sent", None)
        assert [p["message_id"] for p in final["parts"]] == ["1", "3"]
        assert calls[0] != calls[1] == calls[2]
        updates = await db.fetchall(
            "SELECT level,code,json_extract(payload_json,'$.state') FROM mw_job_events WHERE event_type='delivery.updated' ORDER BY event_id"
        )
        assert [tuple(row) for row in updates] == [("INFO", None, "pending"), ("WARNING", "TELEGRAM_429", "pending"), ("INFO", None, "sent")]
    finally:
        await db.close()


async def test_lost_ack_never_resends_after_restart(tmp_path):
    from services.media_workflows.stores.outbox import OutboxStore

    path = tmp_path / "m.db"
    await apply_migrations(path)
    db = await Db.open(path)
    sender = TrackedDelivery(lambda: SimpleNamespace(NOTIFIER_TYPES="telegram", TG_BOT_TOKEN="fixture", TG_CHAT_ID="-1"))
    store = OutboxStore(db, prepare=preparation(sender), clock=lambda: 1000)
    event = await seed(store)
    dispatch = await store.claim(1000, "worker", lease_ms=1000)
    assert dispatch.part.channel == "telegram"
    await db.close()
    db = await Db.open(path)
    store = OutboxStore(db, prepare=preparation(sender), clock=lambda: 2001)
    try:
        assert await store.claim(2001, "new-worker", lease_ms=1000) is None
        view = await store.get(event, "library:default")
        assert view["state"] == "unknown" and view["parts"][0]["state"] == "unknown"
        with pytest.raises(MediaWorkflowError) as caught:
            async with db.transaction() as tx:
                await store.retry_in(tx, event, "library:default", view["revision"])
        assert caught.value.code == "DELIVERY_OUTCOME_UNKNOWN"
    finally:
        await db.close()


@pytest.mark.parametrize("legacy_availability", [False, True], ids=["current", "legacy"])
async def test_middle_429_defers_remaining_parts_across_restart(tmp_path, legacy_availability):
    from services.media_workflows.jobs.delivery import OutboxDispatcher
    from services.media_workflows.stores.outbox import OutboxStore

    path = tmp_path / "outbox.db"
    await apply_migrations(path)
    now = 1000
    calls = []

    async def send(method, **kwargs):
        calls.append(kwargs["json_payload"]["text"])
        if len(calls) == 2:
            return {"ok": False, "error_code": 429, "parameters": {"retry_after": 5}}
        return {"ok": True, "result": {"message_id": len(calls)}}

    config = SimpleNamespace(NOTIFIER_TYPES="telegram", TG_BOT_TOKEN="fixture", TG_CHAT_ID="test-chat")
    sender = TrackedDelivery(lambda: config, call=send)
    db = await Db.open(path)
    try:
        store = OutboxStore(db, prepare=preparation(sender), clock=lambda: now)
        dispatcher = OutboxDispatcher(store, sender.send_part)
        event = await seed(store, size=4200)
        assert await dispatcher.run_once(now) == 1
        assert await dispatcher.run_once(now) == 1
        if legacy_availability:
            # Older stores wrote the receipt deadline but left the queue row immediately due.
            await db.execute("UPDATE mw_outbox SET available_at_ms=? WHERE event_id=?", (now, event))
        now = 2000
        config.NOTIFIER_DRY_RUN = True
        other = await seed(store)
        config.NOTIFIER_DRY_RUN = False
    finally:
        await db.close()

    db = await Db.open(path)
    try:
        store = OutboxStore(db, clock=lambda: now)
        dispatcher = OutboxDispatcher(store, sender.send_part)
        now = 30999
        assert await dispatcher.run_once(now) == 1
        assert len(calls) == 2
        assert (await store.get(other, "library:default"))["state"] == "skipped"
        assert await dispatcher.run_once(now) == 0
        view = await store.get(event, "library:default")
        assert view["state"] == "pending" and [part["state"] for part in view["parts"]] == ["sent", "pending", "pending"]

        # 被限流的第二段先补发，再发第三段，顺序不乱
        now = 31000
        assert await dispatcher.run_once(now) == 1
        assert await dispatcher.run_once(now) == 1
        final = await store.get(event, "library:default")
        assert final["state"] == "sent"
        assert [part["message_id"] for part in final["parts"]] == ["1", "3", "4"]
        assert len(calls) == 4 and calls[1] == calls[2]
        assert await dispatcher.run_once(now) == 0
    finally:
        await db.close()


async def test_rate_limited_telegram_part_leaves_other_channel_available(tmp_path):
    from services.media_workflows.jobs.delivery import OutboxDispatcher
    from services.media_workflows.stores.outbox import OutboxStore

    path = tmp_path / "outbox.db"
    await apply_migrations(path)
    db = await Db.open(path)

    async def limited(method, **kwargs):
        return {"ok": False, "error_code": 429, "parameters": {"retry_after": 5}}

    config = SimpleNamespace(NOTIFIER_TYPES="telegram,dummy", TG_BOT_TOKEN="fixture", TG_CHAT_ID="test-chat")
    sender = TrackedDelivery(lambda: config, call=limited)
    try:
        store = OutboxStore(db, prepare=preparation(sender), clock=lambda: 1000)
        dispatcher = OutboxDispatcher(store, sender.send_part)
        event = await seed(store, size=2500)
        assert await dispatcher.run_once(1000) == 1
        assert await dispatcher.run_once(1000) == 1
        view = await store.get(event, "library:default")
        assert [part["state"] for part in view["parts"]] == ["pending", "pending", "skipped"]
        assert await dispatcher.run_once(30999) == 0
    finally:
        await db.close()


@pytest.mark.parametrize("status", [303, 408, 500, 502, 503, 504])
async def test_emby_gateway_error_after_refresh_stays_unknown_on_restart(tmp_path, status):
    from services.media_workflows.jobs.delivery import OutboxDispatcher
    from services.media_workflows.stores.outbox import OutboxStore

    path = tmp_path / "refresh.db"
    await apply_migrations(path)
    received = []

    def gateway(request):
        received.append((request.method, request.url.path))
        return httpx.Response(status, headers={"Location": "/already-requested"} if status == 303 else {})

    settings = SimpleNamespace(EMBY_BASE_URL="https://emby.invalid", EMBY_API_KEY="fixture")
    async with httpx.AsyncClient(transport=httpx.MockTransport(gateway), follow_redirects=True) as client:
        refresh = EmbyRefreshAdapter(lambda: settings, http=client)
        db = await Db.open(path)
        try:
            store = OutboxStore(db, prepare=refresh.plan, clock=lambda: 1000)
            event = await seed(store, kind="emby.refresh")
            assert await OutboxDispatcher(store, refresh.send_part).run_once(1000) == 1
        finally:
            await db.close()
        db = await Db.open(path)
        try:
            store = OutboxStore(db, clock=lambda: 2000)
            view = await store.get(event, "library:default")
            assert (view["state"], view["parts"][0]["code"], view["actions"]["retry"]) == ("unknown", "EMBY_REFRESH_OUTCOME_UNKNOWN", False)
            with pytest.raises(MediaWorkflowError) as error:
                async with db.transaction() as tx:
                    await store.retry_in(tx, event, "library:default", view["revision"])
            assert error.value.code == "DELIVERY_OUTCOME_UNKNOWN"
            assert await OutboxDispatcher(store, refresh.send_part).run_once(2000) == 0
            assert received == [("POST", "/Library/Refresh")]
        finally:
            await db.close()


@pytest.mark.parametrize(("status", "expected"), [(200, "requested"), (202, "requested"), (204, "requested"), (401, "failed"), (403, "failed")])
async def test_emby_refresh_reports_acceptance_or_access_refusal(status, expected):
    settings = SimpleNamespace(EMBY_BASE_URL="https://emby.invalid", EMBY_API_KEY="fixture")
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(status))) as client:
        refresh = EmbyRefreshAdapter(lambda: settings, http=client)
        receipt = await refresh.refresh_library(DeliveryEvent("event", 1, "emby.refresh", "library:default", None, None, {}))
    assert receipt.state == expected and not receipt.retryable


async def test_emby_retries_only_after_rate_limit_then_records_accepted_request(tmp_path):
    from services.media_workflows.jobs.delivery import OutboxDispatcher
    from services.media_workflows.stores.outbox import OutboxStore

    path = tmp_path / "refresh.db"
    await apply_migrations(path)
    now = 1000
    replies = iter([httpx.Response(429, headers={"Retry-After": "5"}), httpx.Response(202)])
    settings = SimpleNamespace(EMBY_BASE_URL="https://emby.invalid", EMBY_API_KEY="fixture")
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(replies))) as client:
        refresh = EmbyRefreshAdapter(lambda: settings, http=client)
        db = await Db.open(path)
        try:
            store = OutboxStore(db, prepare=refresh.plan, clock=lambda: now)
            event = await seed(store, kind="emby.refresh")
            assert await OutboxDispatcher(store, refresh.send_part).run_once(now) == 1
            view = await store.get(event, "library:default")
            assert (view["state"], view["error"], view["actions"]["retry"]) == ("pending", {"code": "EMBY_RATE_LIMITED"}, False)
        finally:
            await db.close()
        db = await Db.open(path)
        try:
            store = OutboxStore(db, clock=lambda: now)
            dispatcher = OutboxDispatcher(store, refresh.send_part)
            assert (await store.get(event, "library:default"))["state"] == "pending"
            now = 30999
            assert await dispatcher.run_once(now) == 0
            now = 31000
            assert await dispatcher.run_once(now) == 1
            view = await store.get(event, "library:default")
            assert (view["state"], view["parts"][0]["code"], view["actions"]["retry"]) == ("sent", "EMBY_REFRESH_REQUESTED", False)
            assert await dispatcher.run_once(now) == 0
        finally:
            await db.close()


@pytest.mark.parametrize(("retryable", "already_queued"), [(True, False), (False, False), (True, True)])
async def test_legacy_emby_rejection_without_http_status_cannot_resend(tmp_path, retryable, already_queued):
    from services.media_workflows.stores.outbox import OutboxStore

    path = tmp_path / "refresh.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        settings = SimpleNamespace(EMBY_BASE_URL="https://emby.invalid", EMBY_API_KEY="fixture")
        store = OutboxStore(db, prepare=EmbyRefreshAdapter(lambda: settings).plan, clock=lambda: 1000)
        event = await seed(store, kind="emby.refresh")
        claim = await store.claim(1000, "worker", lease_ms=1000)
        await store.record(claim, ChannelReceipt(claim.part.part_id, "rejected_before_send", code="EMBY_REFRESH_REJECTED"), 1000)
        if retryable:
            # Older versions could store this generic rejection as retryable; current ones would queue it for an automatic resend.
            await db.execute("UPDATE mw_outbox SET receipt_json=json_set(receipt_json,'$.parts[0].retryable',json('true')) WHERE event_id=?", (event,))
        if already_queued:
            # Older versions cleared the rejection code when an operator queued the retry.
            await db.execute(
                """UPDATE mw_outbox SET state='pending', available_at_ms=5000, error_code=NULL, receipt_json=json_set(receipt_json,
                '$.parts[0].state','pending','$.parts[0].code',NULL,'$.parts[0].retryable',json('false')) WHERE event_id=?""",
                (event,),
            )
    finally:
        await db.close()
    db = await Db.open(path)
    try:
        store = OutboxStore(db, clock=lambda: 2000)
        view = await store.get(event, "library:default")
        assert (view["state"], view["parts"][0]["state"], view["error"]["code"]) == ("unknown", "unknown", "EMBY_REFRESH_OUTCOME_UNKNOWN")
        assert view["parts"][0]["code"] == "EMBY_REFRESH_OUTCOME_UNKNOWN" and view["counts"] == {"unknown": 1}
        assert not view["actions"]["retry"] and not view["parts"][0]["retryable"]
        assert (await store.list("library:default", state="unknown"))["items"] == [view]
        for state in ("failed", "pending"):
            assert not (await store.list("library:default", state=state))["items"]
        assert (await ConfigStore(db).health(2000))["outbox"] == {"unknown": 1}
        with pytest.raises(MediaWorkflowError) as error:
            async with db.transaction() as tx:
                await store.retry_in(tx, event, "library:default", view["revision"])
        assert error.value.code == "DELIVERY_OUTCOME_UNKNOWN"
        assert await store.claim(5000, "new-worker", lease_ms=1000) is None
    finally:
        await db.close()


async def test_confirmed_emby_access_refusal_remains_failed(tmp_path):
    from services.media_workflows.jobs.delivery import OutboxDispatcher
    from services.media_workflows.stores.outbox import OutboxStore

    path = tmp_path / "refresh.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        settings = SimpleNamespace(EMBY_BASE_URL="https://emby.invalid", EMBY_API_KEY="fixture")
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(403))) as client:
            refresh = EmbyRefreshAdapter(lambda: settings, http=client)
            store = OutboxStore(db, prepare=refresh.plan, clock=lambda: 1000)
            event = await seed(store, kind="emby.refresh")
            assert await OutboxDispatcher(store, refresh.send_part).run_once(1000) == 1
        view = await store.get(event, "library:default")
        assert view["state"] == "failed" and not view["actions"]["retry"]
        assert (await store.list("library:default", state="failed"))["items"] == [view]
        assert (await ConfigStore(db).health(1000))["outbox"] == {"failed": 1}
    finally:
        await db.close()


def _offline_telegram(sends, now):
    async def offline(method, **kwargs):
        sends.append(now[0])
        return {"ok": False, "description": "ConnectError: refused", "_status": 0, "_not_sent": True}

    return offline


async def test_unsent_part_is_resent_with_growing_waits_then_left_for_a_manual_retry(tmp_path):
    from services.media_workflows.jobs.delivery import OutboxDispatcher
    from services.media_workflows.stores.outbox import OutboxStore

    path = tmp_path / "outbox.db"
    await apply_migrations(path)
    db = await Db.open(path)
    now, sends = [1000], []
    config = SimpleNamespace(NOTIFIER_TYPES="telegram", TG_BOT_TOKEN="fixture", TG_CHAT_ID="test-chat")
    sender = TrackedDelivery(lambda: config, call=_offline_telegram(sends, now))
    store = OutboxStore(db, prepare=preparation(sender), clock=lambda: now[0])
    dispatcher = OutboxDispatcher(store, sender.send_part)
    try:
        event = await seed(store)
        waits = []
        while await dispatcher.run_once(now[0]):
            view = await store.get(event, "library:default")
            if view["state"] != "pending":
                break
            assert view["error"] == {"code": "TELEGRAM_NETWORK_UNAVAILABLE"} and not view["actions"]["retry"]
            due = (await db.fetchone("SELECT available_at_ms FROM mw_outbox WHERE event_id=?", (event,)))[0]
            waits.append(due - now[0])
            assert not await dispatcher.run_once(due - 1)
            now[0] = due
        # 连不上 Telegram 时从 30 秒起翻倍等待，最长 30 分钟，最多自动重发 12 次
        assert waits == [min(30_000 * 2**n, 1_800_000) for n in range(12)]
        assert len(sends) == 13
        view = await store.get(event, "library:default")
        assert (view["state"], view["error"], view["actions"]) == ("failed", {"code": "TELEGRAM_NETWORK_UNAVAILABLE"}, {"retry": True, "resend": False})
        assert not await dispatcher.run_once(now[0] + 86_400_000)
        # 手动重试后照样有一轮自动重发
        async with db.transaction() as tx:
            await store.retry_in(tx, event, "library:default", view["revision"])
        assert await dispatcher.run_once(now[0]) == 1
        again = await store.get(event, "library:default")
        assert again["state"] == "pending" and len(sends) == 14
        due = (await db.fetchone("SELECT available_at_ms FROM mw_outbox WHERE event_id=?", (event,)))[0]
        assert due - now[0] == 30_000
    finally:
        await db.close()


async def test_a_test_push_reports_its_first_outcome_without_an_automatic_resend(tmp_path):
    from services.media_workflows.jobs.delivery import OutboxDispatcher
    from services.media_workflows.stores.outbox import OutboxStore

    path = tmp_path / "outbox.db"
    await apply_migrations(path)
    db = await Db.open(path)
    now, sends = [1000], []
    config = SimpleNamespace(NOTIFIER_TYPES="telegram", TG_BOT_TOKEN="fixture", TG_CHAT_ID="test-chat")
    sender = TrackedDelivery(lambda: config, call=_offline_telegram(sends, now))
    store = OutboxStore(db, prepare=preparation(sender), clock=lambda: now[0])
    dispatcher = OutboxDispatcher(store, sender.send_part)
    try:
        event = await seed(store, extra={"kind": "media.notification.test"})
        assert await dispatcher.run_once(1000) == 1
        view = await store.get(event, "library:default")
        assert (view["state"], view["error"], view["actions"]["retry"]) == ("failed", {"code": "TELEGRAM_NETWORK_UNAVAILABLE"}, True)
        assert not await dispatcher.run_once(10**12)
        assert sends == [1000]
    finally:
        await db.close()


async def test_unknown_outcome_is_resent_only_on_request(tmp_path):
    from services.media_workflows.jobs.delivery import OutboxDispatcher
    from services.media_workflows.stores.outbox import OutboxStore

    path = tmp_path / "outbox.db"
    await apply_migrations(path)
    db = await Db.open(path)
    calls = []
    replies = iter([{"ok": False, "description": "ReadTimeout: timed out", "_status": 0, "_delivery_unknown": True}, {"ok": True, "result": {"message_id": 8}}])

    async def send(method, **kwargs):
        calls.append(kwargs["json_payload"]["text"])
        return next(replies)

    config = SimpleNamespace(NOTIFIER_TYPES="telegram", TG_BOT_TOKEN="fixture", TG_CHAT_ID="test-chat")
    sender = TrackedDelivery(lambda: config, call=send)
    store = OutboxStore(db, prepare=preparation(sender), clock=lambda: 1000)
    dispatcher = OutboxDispatcher(store, sender.send_part)
    try:
        event = await seed(store)
        assert await dispatcher.run_once(1000) == 1
        view = await store.get(event, "library:default")
        assert (view["state"], view["error"], view["actions"]) == ("unknown", {"code": "DELIVERY_OUTCOME_UNKNOWN"}, {"retry": False, "resend": True})
        # 可能已经送到了：不自动重发，也不算「没发出去、可以放心重试」
        assert not await dispatcher.run_once(10**12)
        with pytest.raises(MediaWorkflowError) as unsafe:
            async with db.transaction() as tx:
                await store.retry_in(tx, event, "library:default", view["revision"])
        assert unsafe.value.code == "DELIVERY_OUTCOME_UNKNOWN"
        with pytest.raises(MediaWorkflowError) as stale:
            async with db.transaction() as tx:
                await store.resend_in(tx, event, "library:default", view["revision"] - 1)
        assert stale.value.code == "REVISION_CONFLICT"
        async with db.transaction() as tx:
            queued = await store.resend_in(tx, event, "library:default", view["revision"])
        assert (queued["state"], queued["error"], queued["actions"]) == ("pending", None, {"retry": False, "resend": False})
        assert await dispatcher.run_once(1000) == 1
        final = await store.get(event, "library:default")
        assert (final["state"], final["parts"][0]["message_id"]) == ("sent", "8")
        assert len(calls) == 2 and calls[0] == calls[1]
        with pytest.raises(MediaWorkflowError) as finished:
            async with db.transaction() as tx:
                await store.resend_in(tx, event, "library:default", final["revision"])
        assert finished.value.code == "ACTION_NOT_SUPPORTED"
    finally:
        await db.close()
