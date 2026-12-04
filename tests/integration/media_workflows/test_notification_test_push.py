import json
from types import SimpleNamespace

import pytest

from integrations.media_workflows.postprocess import EmbyRefreshAdapter, NativeNotificationAdapter
from notifier.tracked_delivery import TrackedDelivery

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("dry_run", [True, False])
async def test_test_push_is_tracked_and_idempotent_without_credential_exposure(media_client, dry_run):
    calls = []
    settings = SimpleNamespace(NOTIFIER_DRY_RUN=dry_run, NOTIFIER_TYPES="telegram", TG_BOT_TOKEN="fixture-only-secret", TG_CHAT_ID="123", TG_PARSE_MODE="HTML")

    async def send(method, **kwargs):
        calls.append((method, kwargs))
        return {"ok": True, "result": {"message_id": 9}}

    runtime = media_client.runtime
    adapter = NativeNotificationAdapter(TrackedDelivery(lambda: settings, call=send), EmbyRefreshAdapter(lambda: settings))
    runtime.outbox.prepare_in = adapter.prepare_in
    runtime.delivery.send_part = adapter.send_part
    result = await media_client.post("/api/media/config-tools/notifications/test", json={"channel": "telegram"}, headers={"Idempotency-Key": "test-push"})
    assert result.status_code == 202, result.text
    event_id = result.json()["data"]["event_id"]
    assert "fixture-only-secret" not in result.text
    duplicate = await media_client.post("/api/media/config-tools/notifications/test", json={"channel": "telegram"}, headers={"Idempotency-Key": "test-push"})
    assert duplicate.json()["data"]["event_id"] == event_id
    assert await runtime.delivery.run_once(runtime.jobs.clock())
    row = await runtime.db.fetchone("SELECT state,payload_json FROM mw_outbox WHERE event_id=?", (event_id,))
    assert row["state"] == ("skipped" if dry_run else "sent")
    assert "fixture-only-secret" not in row["payload_json"]
    if dry_run:
        assert calls == []
    else:
        assert len(calls) == 1 and calls[0][0] == "sendMessage"
        assert "测试通知" in calls[0][1]["json_payload"]["text"]
        assert json.loads(row["payload_json"])["kind"] == "media.notification.test"


@pytest.mark.parametrize(
    ("types", "token", "chat", "dry_run", "enabled", "configured", "state"),
    [
        ("", "fixture-status-secret", "-1009998765432", False, True, True, "ready"),
        ("telegram", " ", "-1009998765432", False, True, False, "unconfigured"),
        ("telegram", "fixture-status-secret", "", False, True, False, "unconfigured"),
        ("telegram", "fixture-status-secret", "-1009998765432", True, True, True, "dry_run"),
        ("dummy", "fixture-status-secret", "-1009998765432", False, False, True, "disabled"),
        ("unsupported, Telegram, telegram", "fixture-status-secret", "-1009998765432", False, True, True, "ready"),
    ],
)
async def test_notification_status_is_redacted_read_only_and_follows_delivery_settings(media_client, types, token, chat, dry_run, enabled, configured, state):
    runtime = media_client.runtime
    runtime.notification_settings = lambda: SimpleNamespace(NOTIFIER_TYPES=types, TG_BOT_TOKEN=token, TG_CHAT_ID=chat, NOTIFIER_DRY_RUN=dry_run)
    before = (await runtime.db.fetchone("SELECT count(*) FROM mw_outbox"))[0]
    url = "/api/media/config-tools/notifications/status"
    response = await media_client.get(url)
    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"telegram": {"enabled": enabled, "configured": configured, "state": state}}
    assert "fixture-status-secret" not in response.text and "-1009998765432" not in response.text
    assert (await media_client.get(url)).json()["data"] == response.json()["data"]
    assert (await runtime.db.fetchone("SELECT count(*) FROM mw_outbox"))[0] == before
