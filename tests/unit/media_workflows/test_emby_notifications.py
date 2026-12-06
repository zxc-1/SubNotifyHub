import asyncio
import json
from types import SimpleNamespace

import pytest

from core.dedup_key import compute_enqueue_dedup
from domain.events import NotificationJob, SourceEvent
from notifier.notifiers import aggregator


def episode(server, number, *, event="library.new", series_id="42"):
    return NotificationJob(
        text="演示",
        media_type="Episode",
        media_key=f"episode-{number}",
        item_id=str(number),
        series_id=series_id,
        series_name="剧集",
        season_number=1,
        episode_number=number,
        event=event,
        source_event=SourceEvent(raw={"Server": {"Id": server}}, event=event),
    )


def test_dedup_scopes_emby_servers_and_separates_deleted_items():
    payload = {"Event": "library.new", "Item": {"Id": "abc", "Type": "Movie"}, "Server": {"Id": "one"}}
    key = compute_enqueue_dedup(payload)[0]
    assert key != compute_enqueue_dedup({**payload, "Server": {"Id": "two"}})[0]
    assert key != compute_enqueue_dedup({**payload, "Event": "library.deleted"})[0]
    assert compute_enqueue_dedup(episode("one", 1))[0] != compute_enqueue_dedup(episode("two", 1))[0]


@pytest.mark.asyncio
async def test_only_library_new_episode_with_series_id_debounces_per_server(monkeypatch):
    sent = []

    class Base:
        async def send(self, content):
            sent.append(content)

    monkeypatch.setattr(aggregator, "get_settings", lambda: SimpleNamespace(NOTIFIER_AGGREGATE_WINDOW=0.24, NOTIFIER_AGGREGATE_MAX_ITEMS=20))
    sender = aggregator.AggregatingNotifier(Base())
    try:
        await sender.send(episode("a", 1, event="playback.start"))
        await sender.send(episode("a", 1, series_id=None))
        assert len(sent) == 2
        await sender.send(episode("a", 1))
        await sender.send(episode("b", 1))
        await asyncio.sleep(0.15)
        await sender.send(episode("a", 2))
        await asyncio.sleep(0.13)
        assert len(sent) == 3 and sent[-1].source_event.raw["Server"]["Id"] == "b"
    finally:
        await sender.aclose()
    assert len(sent) == 4 and "共 2 集" in sent[-1].text


@pytest.mark.asyncio
async def test_notification_switch_keeps_ingest_monitor_without_notification_worker(monkeypatch):
    from api import webhook
    from application.usecases.media_workflows.emby_servers import WebhookDecision

    events = []

    async def decision(payload, *, on_known_server, **_kwargs):
        on_known_server(payload)
        return WebhookDecision("IGNORED")

    runtime = SimpleNamespace(enabled=True, ready=True, emby_servers=SimpleNamespace(webhook=decision), emby_deletions=None)
    payload = {"Event": "library.new", "Server": {"Id": "alpha"}}

    class Request:
        url = SimpleNamespace(path="/emby/webhook")
        app = SimpleNamespace(state=SimpleNamespace(media_workflows=runtime))

        async def json(self):
            return payload

    monkeypatch.setattr(webhook, "verify_emby_webhook", lambda req: None)
    monkeypatch.setattr(webhook, "get_remote_ip", lambda req: "127.0.0.1")
    monkeypatch.setattr(webhook, "get_ctx", lambda req: SimpleNamespace())
    monkeypatch.setattr(webhook, "schedule_ingest_monitor", events.append)
    assert (await webhook.emby_webhook(Request())).status_code == 200
    assert events == [payload]


@pytest.mark.asyncio
async def test_emby_event_keeps_the_original_notification_while_the_native_runtime_is_not_ready(monkeypatch):
    from api import webhook

    asked, ingested, monitored = [], [], []

    async def decision(payload, **_kwargs):
        asked.append(payload)
        raise AssertionError("a runtime that is not ready cannot read its Emby server settings")

    async def ingest(notification, *, worker, **_kwargs):
        ingested.append((notification, worker))
        return SimpleNamespace(status="ACCEPTED", item_id="item-7", item_name="演示")

    worker = object()
    runtime = SimpleNamespace(enabled=True, ready=False, reason="MEDIA_KEY_MISSING", emby_servers=SimpleNamespace(webhook=decision), emby_deletions=None)
    payload = {"Event": "library.new", "Item": {"Id": "item-7", "Type": "Movie"}, "Server": {"Id": "alpha"}}

    class Request:
        url = SimpleNamespace(path="/emby/webhook")
        app = SimpleNamespace(state=SimpleNamespace(media_workflows=runtime, notifier_worker=worker))

        async def json(self):
            return payload

    monkeypatch.setattr(webhook, "verify_emby_webhook", lambda req: None)
    monkeypatch.setattr(webhook, "get_remote_ip", lambda req: "127.0.0.1")
    monkeypatch.setattr(webhook, "get_ctx", lambda req: SimpleNamespace())
    monkeypatch.setattr(webhook, "ingest_emby_webhook", ingest)
    monkeypatch.setattr(webhook, "schedule_ingest_monitor", monitored.append)
    response = await webhook.emby_webhook(Request())
    assert response.status_code == 200
    assert json.loads(response.body)["data"] == {"status": "ACCEPTED", "item_id": "item-7"}
    assert ingested == [(payload, worker)] and monitored == [payload] and asked == []


@pytest.mark.asyncio
async def test_refresh_target_ignores_native_server_rows():
    from hashlib import sha256

    from domain.media_workflows.models import DeliveryEvent
    from integrations.media_workflows.postprocess import EmbyRefreshAdapter

    class NativeRows:
        async def fetchone(self, sql, *args):
            raise AssertionError("the refresh target must not depend on native Emby rows: " + sql)

    adapter = EmbyRefreshAdapter(lambda: SimpleNamespace(EMBY_BASE_URL="http://integration/", EMBY_API_KEY="fixture"))
    event = DeliveryEvent("one", 1, "emby.refresh", "library:default", None, None, {})
    frozen = await adapter.plan_in(NativeRows(), event)
    assert frozen.parts[0].destination == "http://integration"
    assert frozen.parts[0].credential_revision == sha256(b"fixture").hexdigest()


def test_native_server_aggregation_can_be_enabled_without_global_window():
    from notifier.notifier_factory import build_notifier

    settings = SimpleNamespace(MEDIA_WORKFLOWS_ENABLED=True, NOTIFIER_AGGREGATE_WINDOW=0)
    assert isinstance(build_notifier(settings, downstream=object()), aggregator.AggregatingNotifier)


def test_playback_progress_and_failure_identity_are_retained():
    from application.usecases.media_workflows.emby_servers import _notification

    server = {"name": "影院", "url": "http://server", "server_id": "s", "aggregate_seconds": 0}
    content = _notification("playback.pause", server, {"Name": "Film", "RunTimeTicks": 400}, "one", {"PlaybackInfo": {"PositionTicks": 100}})
    assert "25%" in content.text
    failure = _notification("user.authenticationfailed", server, {}, "", {"NotificationUsername": "user-123"})
    assert "user-123" in failure.text
