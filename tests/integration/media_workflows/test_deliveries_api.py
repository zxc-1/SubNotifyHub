import json
import sqlite3

import httpx
import pytest

from domain.media_workflows.models import CommandContext, MediaActor
from tests.media_workflows_fake_drive import FakeDrive

pytestmark = pytest.mark.asyncio


async def test_deliveries_reads_authorized_outbox_and_skips_dry_run(media_client):
    rt = media_client.runtime
    async with rt.db.transaction() as tx:
        event = await rt.events.append_in(
            tx,
            "strm.changed",
            context=CommandContext("system", "system", "r", "t", rt.backend_instance_id),
            owner_key="library:default",
            payload={"counts": {"changed": 1}},
        )
        event_id = await rt.outbox.enqueue_in(tx, source_event_id=event["event_id"], owner_key="library:default", kind="notify", payload={"changed": 1})
    r = await media_client.get("/api/media/deliveries")
    assert r.status_code == 200 and r.json()["data"]["items"][0]["event_id"] == event_id
    assert await rt.delivery.run_once(rt.jobs.clock()) == 1
    r = await media_client.get("/api/media/deliveries/" + event_id)
    data = r.json()["data"]
    assert data["state"] == "skipped" and not data["actions"]["retry"]
    refused = await media_client.post(
        f"/api/media/deliveries/{event_id}/retry", json={"expected_revision": data["revision"]}, headers={"Idempotency-Key": "try"}
    )
    assert refused.status_code == 409


async def _subscription_body(runtime):
    runtime.subscription_commands.drive = FakeDrive()
    binding = await runtime.library.confirm_binding(None, "management-test", "test:isolated")
    return {"media_type": "movie", "tmdb_id": 73, "title": "Fixture Film", "lifecycle": "paused", "target": {"binding_id": binding.binding_id, "root_id": "0"}}


async def test_subscription_management_notifies_once_per_committed_change_through_http(media_client, monkeypatch):
    rt = media_client.runtime
    base = "/api/media/subscriptions"
    body = await _subscription_body(rt)
    silent = await media_client.post(base, headers={"Idempotency-Key": "default"}, json={**body, "tmdb_id": 74})
    assert silent.status_code == 201, silent.text
    assert not (await media_client.get("/api/media/deliveries")).json()["data"]["items"]

    rt.settings.NOTIFIER_DRY_RUN = False
    rt.settings.NOTIFIER_TYPES = "telegram"
    rt.settings.TG_BOT_TOKEN = "fixture-token"
    rt.settings.TG_CHAT_ID = "-42"
    messages = []

    def telegram(request):
        assert request.method == "POST" and request.url.path.endswith("/sendMessage")
        message = json.loads(request.content)
        assert message["chat_id"] == "-42"
        messages.append(message["text"])
        return httpx.Response(200, json={"ok": True, "result": {"message_id": len(messages)}})

    async def mutate(method, url, key, payload, status):
        for _ in range(2):
            response = await media_client.request(method, url, headers={"Idempotency-Key": key}, json=payload)
            assert response.status_code == status, response.text
        return response.json()["data"]

    async with httpx.AsyncClient(transport=httpx.MockTransport(telegram)) as upstream:

        async def get_http_client():
            return upstream

        monkeypatch.setattr("integrations.telegram_client.get_http_client", get_http_client)
        body["policy"] = {"postprocess": {"notify": True, "emby_refresh": True}}
        created = (await mutate("POST", base, "create", body, 201))["subscription"]
        sub_id = created["subscription_id"]
        item_url = f"{base}/{sub_id}"
        actor = MediaActor("hotlist:test", False, frozenset({"library:default"}))
        existing = await rt.subscription_commands.ensure(actor, body, "ensure-existing")
        assert existing["subscription"]["subscription_id"] == sub_id and not existing["changed"]
        changed = await mutate("PATCH", item_url, "edit", {"expected_revision": created["revision"], "display_name": "New Name"}, 200)
        archived = await mutate("DELETE", f"{item_url}?expected_revision={changed['revision']}", "archive", None, 200)
        assert archived["lifecycle"] == "archived"
        rows = (await media_client.get("/api/media/deliveries")).json()["data"]["items"]
        assert len(rows) == 3
        assert all((row["kind"], row["state"], row["job_id"], row["subscription_id"]) == ("notify", "pending", None, sub_id) for row in rows)
        sources = await rt.db.fetchall(
            """SELECT e.event_type,e.subscription_id,e.job_id,json_extract(e.payload_json,'$.kind') AS kind
               FROM mw_outbox d JOIN mw_job_events e ON e.event_id=d.source_event_id ORDER BY e.event_id"""
        )
        assert [tuple(row) for row in sources] == [
            ("subscription.updated", sub_id, None, "media.subscription." + name) for name in ("created", "updated", "archived")
        ]
        assert messages == []
        for _ in rows:
            assert await rt.delivery.run_once(rt.jobs.clock()) == 1
        assert not await rt.delivery.run_once(rt.jobs.clock())
    assert all(text.startswith("订\u200b阅") for text in messages)
    assert sorted(text.replace("\u200b", "") for text in messages) == sorted(["订阅已创建\nFixture Film", "订阅设置已更新\nNew Name", "订阅已归档\nNew Name"])
    for row in rows:
        receipt = (await media_client.get("/api/media/deliveries/" + row["event_id"])).json()["data"]
        assert receipt["state"] == "sent" and receipt["parts"][0]["message_id"] in {"1", "2", "3"}


async def test_subscription_and_idempotency_roll_back_if_management_outbox_cannot_commit(media_client):
    rt = media_client.runtime
    body = await _subscription_body(rt)
    body["policy"] = {"postprocess": {"notify": True}}
    actor = MediaActor("admin:test", True, frozenset({"library:default"}))
    await rt.db.execute("""CREATE TRIGGER reject_test_notification BEFORE INSERT ON mw_outbox
                           BEGIN SELECT RAISE(ABORT,'outbox fixture failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="outbox fixture failure"):
        await rt.subscription_commands.create(actor, body, "atomic")
    assert not await rt.db.fetchall("SELECT 1 FROM mw_subscriptions")
    assert not await rt.db.fetchall("SELECT 1 FROM mw_job_events WHERE event_type='subscription.updated'")
    assert not await rt.db.fetchall("SELECT 1 FROM mw_idempotency WHERE request_key='atomic'")
    await rt.db.execute("DROP TRIGGER reject_test_notification")
    await rt.subscription_commands.create(actor, body, "atomic")
    assert (await rt.db.fetchone("SELECT count(*) FROM mw_outbox"))[0] == 1


async def test_unknown_notification_is_resent_through_http_only_on_request(media_client, monkeypatch):
    rt = media_client.runtime
    rt.settings.NOTIFIER_DRY_RUN = False
    rt.settings.NOTIFIER_TYPES = "telegram"
    rt.settings.TG_BOT_TOKEN = "fixture-token"
    rt.settings.TG_CHAT_ID = "-42"
    outcomes = iter([httpx.ReadTimeout, None])
    texts = []

    def telegram(request):
        texts.append(json.loads(request.content)["text"])
        if (failure := next(outcomes)) is not None:
            raise failure("timed out after the request was written", request=request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 5}})

    async with rt.db.transaction() as tx:
        event = await rt.events.append_in(
            tx,
            "strm.changed",
            context=CommandContext("system", "system", "r", "t", rt.backend_instance_id),
            owner_key="library:default",
            payload={"counts": {"changed": 1}},
        )
        event_id = await rt.outbox.enqueue_in(tx, source_event_id=event["event_id"], owner_key="library:default", kind="notify", payload={"changed": 1})
    url = f"/api/media/deliveries/{event_id}"
    async with httpx.AsyncClient(transport=httpx.MockTransport(telegram)) as upstream:

        async def get_http_client():
            return upstream

        monkeypatch.setattr("integrations.telegram_client.get_http_client", get_http_client)
        assert await rt.delivery.run_once(rt.jobs.clock()) == 1
        data = (await media_client.get(url)).json()["data"]
        assert (data["state"], data["actions"]) == ("unknown", {"retry": False, "resend": True})
        unsafe = await media_client.post(url + "/retry", json={"expected_revision": data["revision"]}, headers={"Idempotency-Key": "safe-retry"})
        assert unsafe.status_code == 409 and unsafe.json()["error"]["code"] == "DELIVERY_OUTCOME_UNKNOWN"
        for _ in range(2):
            resent = await media_client.post(url + "/resend", json={"expected_revision": data["revision"]}, headers={"Idempotency-Key": "resend"})
            assert resent.status_code == 202, resent.text
        assert resent.json()["data"]["state"] == "pending"
        assert await rt.delivery.run_once(rt.jobs.clock()) == 1
        assert not await rt.delivery.run_once(rt.jobs.clock())
    final = (await media_client.get(url)).json()["data"]
    assert (final["state"], final["parts"][0]["message_id"], final["actions"]) == ("sent", "5", {"retry": False, "resend": False})
    assert len(texts) == 2 and texts[0] == texts[1]
    finished = await media_client.post(url + "/resend", json={"expected_revision": final["revision"]}, headers={"Idempotency-Key": "late"})
    assert finished.status_code == 409 and finished.json()["error"]["code"] == "ACTION_NOT_SUPPORTED"
