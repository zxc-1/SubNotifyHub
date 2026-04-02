from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from domain.events import SourceEvent
from domain.models import EmbyItem, LocalMeta, NotificationContent
from notifier.service import enrich_covers, pipeline_content, pipeline_enrich, pipeline_extract
from notifier.telegram.flow_types import TelegramSendContext
from notifier.telegram.telegram_notifier import TelegramNotifier
from notifier.telegram.types import FormattedText, TextChunk
from notifier.worker import NotificationWorker
from ports.worker import EnqueueResult, EnqueueStatus
from services.tgbot import usecases as tgbot_usecases


def test_normalize_source_payload_accepts_typed_event() -> None:
    payload = {"Event": "library.new", "Item": {"Id": "1", "Name": "Demo", "Type": "Movie"}}
    event = SourceEvent.from_payload(payload)

    source_event, payload_dict, item_raw = pipeline_extract._normalize_source_payload(event)  # type: ignore[attr-defined]

    assert source_event is event
    assert payload_dict["Event"] == "library.new"
    assert item_raw["Id"] == "1"


def test_resolution_label_from_height_maps_common_buckets() -> None:
    assert pipeline_enrich._resolution_label_from_height(2160) == "4K"  # type: ignore[attr-defined]
    assert pipeline_enrich._resolution_label_from_height(1080) == "1080p"  # type: ignore[attr-defined]
    assert pipeline_enrich._resolution_label_from_height(720) == "720p"  # type: ignore[attr-defined]
    assert pipeline_enrich._resolution_label_from_height(None) is None  # type: ignore[attr-defined]


def test_build_display_title_handles_episode_and_adult() -> None:
    item = EmbyItem(Id="1", Name="Episode 2", Type="Episode")

    episode_title = pipeline_content._build_display_title(  # type: ignore[attr-defined]
        local_meta_final=LocalMeta(
            title="Episode 2",
            media_type="Episode",
            series_name="The Show",
            season_number=1,
            episode_number=2,
        ),
        item=item,
        is_adult=False,
        nfo_meta=None,
    )
    adult_title = pipeline_content._build_display_title(  # type: ignore[attr-defined]
        local_meta_final=LocalMeta(title="MIDV-999 Great Movie", code="MIDV-999"),
        item=EmbyItem(Id="2", Name="MIDV-999 Great Movie", Type="Movie"),
        is_adult=True,
        nfo_meta=None,
    )

    assert episode_title == "The Show S01E02"
    assert adult_title == "🔞 MIDV-999 Great Movie"


def test_invalid_emby_backdrop_url_requires_tag() -> None:
    assert enrich_covers._is_probably_invalid_emby_backdrop_url(  # type: ignore[attr-defined]
        "http://emby.local/Items/1/Images/Backdrop/0?api_key=k"
    )
    assert not enrich_covers._is_probably_invalid_emby_backdrop_url(  # type: ignore[attr-defined]
        "http://emby.local/Items/1/Images/Backdrop/0?tag=ok&api_key=k"
    )


def test_telegram_send_delegates_to_new_helper_chain(monkeypatch) -> None:
    notifier = TelegramNotifier(settings=SimpleNamespace(TG_BOT_TOKEN="token", TG_CHAT_ID="42", TG_PARSE_MODE="Markdown"))
    calls: list[str] = []

    def fake_normalize(content):  # type: ignore[no-untyped-def]
        calls.append("normalize")
        return "ctx-1"

    def fake_build_chunks(ctx):  # type: ignore[no-untyped-def]
        calls.append("chunks")
        assert ctx == "ctx-1"
        return "ctx-2"

    def fake_resolve_image(ctx):  # type: ignore[no-untyped-def]
        calls.append("image")
        assert ctx == "ctx-2"
        return "ctx-3"

    async def fake_primary(ctx):  # type: ignore[no-untyped-def]
        calls.append("primary")
        assert ctx == "ctx-3"
        return False

    async def fake_degraded(ctx):  # type: ignore[no-untyped-def]
        calls.append("degraded")
        assert ctx == "ctx-3"

    def fake_finalize(ctx):  # type: ignore[no-untyped-def]
        calls.append("finalize")
        assert ctx == "ctx-3"

    monkeypatch.setattr(notifier, "normalize_send_input", fake_normalize)
    monkeypatch.setattr(notifier, "build_send_chunks", fake_build_chunks)
    monkeypatch.setattr(notifier, "resolve_send_image", fake_resolve_image)
    monkeypatch.setattr(notifier, "try_primary_send", fake_primary)
    monkeypatch.setattr(notifier, "try_degraded_send", fake_degraded)
    monkeypatch.setattr(notifier, "finalize_send_metrics", fake_finalize)

    asyncio.run(notifier.send(NotificationContent(text="demo")))

    assert calls == ["normalize", "chunks", "image", "primary", "degraded", "finalize"]


def test_telegram_build_send_chunks_populates_context_snapshot(monkeypatch) -> None:
    notifier = TelegramNotifier(settings=SimpleNamespace(TG_BOT_TOKEN="token", TG_CHAT_ID="42", TG_PARSE_MODE="Markdown"))
    formatted = FormattedText(
        plain_full_text="hello world",
        entities_char_full=[],
        caption="hello",
        overflow="world",
        caption_entities_char=[],
        overflow_entities_char=[],
    )
    ctx = TelegramSendContext(
        content=NotificationContent(text="hello world", cover_url="https://img.example/poster.jpg"),
        formatted_text=formatted,
    )

    monkeypatch.setattr(
        "notifier.telegram.telegram_notifier.build_text_chunks",
        lambda text, *, entities_char: [TextChunk(text="hello"), TextChunk(text="world")],  # type: ignore[no-untyped-def]
    )
    monkeypatch.setattr(
        "notifier.telegram.telegram_notifier._build_image_candidates",
        lambda content: ["cover"],  # type: ignore[no-untyped-def]
    )

    result = notifier.build_send_chunks(ctx)

    assert result is ctx
    assert ctx.chunks == ["hello", "world"]
    assert ctx.image_candidates == ["cover"]


@pytest.mark.asyncio
async def test_telegram_resolve_send_image_sets_send_mode_and_fallback_reason() -> None:
    notifier = TelegramNotifier(settings=SimpleNamespace(TG_BOT_TOKEN="token", TG_CHAT_ID="42", TG_PARSE_MODE="Markdown"))
    formatted = FormattedText(
        plain_full_text="hello",
        entities_char_full=[],
        caption="hello",
        overflow="",
        caption_entities_char=[],
        overflow_entities_char=[],
    )

    prefer_text_ctx = TelegramSendContext(
        content=NotificationContent(text="hello", prefer_text_only=True),
        formatted_text=formatted,
        image_candidates=["cover"],
    )
    no_image_ctx = TelegramSendContext(
        content=NotificationContent(text="hello"),
        formatted_text=formatted,
        image_candidates=[],
    )
    photo_ctx = TelegramSendContext(
        content=NotificationContent(text="hello"),
        formatted_text=formatted,
        image_candidates=["cover"],
    )

    await notifier.resolve_send_image(prefer_text_ctx)
    await notifier.resolve_send_image(no_image_ctx)
    await notifier.resolve_send_image(photo_ctx)

    assert prefer_text_ctx.send_mode == "text_only"
    assert prefer_text_ctx.fallback_reason == "prefer_text_only"
    assert no_image_ctx.send_mode == "text_fallback"
    assert no_image_ctx.fallback_reason == "no_image_candidates"
    assert photo_ctx.send_mode == "photo_or_fallback"
    assert photo_ctx.fallback_reason == ""


def test_notification_worker_enqueue_delegates_to_new_helper_chain(monkeypatch) -> None:
    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    calls: list[str] = []
    state = object()

    def fake_build(payload):  # type: ignore[no-untyped-def]
        calls.append("build")
        assert payload == {"event": "demo"}
        return state

    async def fake_reserve(state_arg):  # type: ignore[no-untyped-def]
        calls.append("reserve")
        assert state_arg is state
        return None

    async def fake_persist(state_arg):  # type: ignore[no-untyped-def]
        calls.append("persist")
        assert state_arg is state
        return EnqueueResult.ok_result(status=EnqueueStatus.OK), True

    async def fake_finalize(state_arg, *, success):  # type: ignore[no-untyped-def]
        calls.append(f"finalize:{success}")
        assert state_arg is state

    monkeypatch.setattr(worker, "build_worker_state", fake_build)
    monkeypatch.setattr(worker, "reserve_enqueue_dedup", fake_reserve)
    monkeypatch.setattr(worker, "persist_queue_entry", fake_persist)
    monkeypatch.setattr(worker, "finalize_enqueue_result", fake_finalize)

    result = asyncio.run(worker.enqueue({"event": "demo"}))

    assert result.status == EnqueueStatus.OK
    assert calls == ["build", "reserve", "persist", "finalize:True"]


def test_notification_worker_run_loop_delegates_to_new_helper_chain(monkeypatch) -> None:
    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    calls: list[str] = []
    sentinel = object()
    worker._sentinel = sentinel

    async def fake_load_next_envelope(worker_id):  # type: ignore[no-untyped-def]
        calls.append(f"load:{worker_id}")
        return sentinel

    async def fake_process(item, *, worker_id):  # type: ignore[no-untyped-def]
        calls.append(f"process:{worker_id}")
        assert item is sentinel
        return True

    async def fake_handle(item, *, worker_id, exc):  # type: ignore[no-untyped-def]
        calls.append(f"handle:{worker_id}")
        del item, worker_id, exc

    async def fake_ack(item):  # type: ignore[no-untyped-def]
        calls.append("ack")
        assert item is sentinel

    monkeypatch.setattr(worker, "load_next_envelope", fake_load_next_envelope)
    monkeypatch.setattr(worker, "process_envelope", fake_process)
    monkeypatch.setattr(worker, "handle_retry_or_deadletter", fake_handle)
    monkeypatch.setattr(worker, "acknowledge_envelope", fake_ack)

    asyncio.run(worker._run_loop(5))

    assert calls == ["load:5", "process:5", "ack"]


def test_notification_worker_run_loop_unexpected_exception_routes_to_handler_failure(monkeypatch) -> None:
    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    calls: list[str] = []
    sentinel = object()
    payload = {"event": "demo", "_trace_id": "trace-1", "_kind": "kind-1"}
    worker._sentinel = sentinel

    items = iter([payload, sentinel])

    async def fake_load_next_envelope(worker_id):  # type: ignore[no-untyped-def]
        calls.append(f"load:{worker_id}")
        return next(items)

    async def fake_process(item, *, worker_id):  # type: ignore[no-untyped-def]
        calls.append(f"process:{worker_id}")
        if item is sentinel:
            return True
        raise RuntimeError("boom")

    async def fake_handle_handler_failure(exc, *, payload, env, trace_id, kind):  # type: ignore[no-untyped-def]
        calls.append("handle_handler_failure")
        assert str(exc) == "boom"
        assert payload == {"event": "demo", "_trace_id": "trace-1", "_kind": "kind-1"}
        assert env is None
        assert trace_id == "trace-1"
        assert kind == "kind-1"

    async def fake_ack(item):  # type: ignore[no-untyped-def]
        calls.append(f"ack:{'sentinel' if item is sentinel else 'payload'}")

    monkeypatch.setattr(worker, "load_next_envelope", fake_load_next_envelope)
    monkeypatch.setattr(worker, "process_envelope", fake_process)
    monkeypatch.setattr(worker, "_handle_handler_failure", fake_handle_handler_failure)
    monkeypatch.setattr(worker, "acknowledge_envelope", fake_ack)

    asyncio.run(worker._run_loop(7))

    assert calls == [
        "load:7",
        "process:7",
        "handle_handler_failure",
        "ack:payload",
        "load:7",
        "process:7",
        "ack:sentinel",
    ]


def test_save_settings_delegates_to_new_helper_chain(monkeypatch) -> None:
    calls: list[str] = []

    async def fake_parse(request):  # type: ignore[no-untyped-def]
        calls.append("parse")
        assert request == "request"
        return "state-1"

    def fake_normalize(state):  # type: ignore[no-untyped-def]
        calls.append("normalize")
        assert state == "state-1"
        return "state-2"

    async def fake_apply(state):  # type: ignore[no-untyped-def]
        calls.append("apply")
        assert state == "state-2"
        return "state-3"

    async def fake_write(state):  # type: ignore[no-untyped-def]
        calls.append("write")
        assert state == "state-3"
        return "state-4"

    async def fake_build(state):  # type: ignore[no-untyped-def]
        calls.append("build")
        assert state == "state-4"
        return {"ok": True}

    monkeypatch.setattr(tgbot_usecases, "parse_settings_request", fake_parse)
    monkeypatch.setattr(tgbot_usecases, "normalize_settings_form", fake_normalize)
    monkeypatch.setattr(tgbot_usecases, "apply_env_diff", fake_apply)
    monkeypatch.setattr(tgbot_usecases, "write_reload_or_rollback", fake_write)
    monkeypatch.setattr(tgbot_usecases, "build_settings_response", fake_build)

    result = asyncio.run(tgbot_usecases.save_settings("request"))  # type: ignore[arg-type]

    assert result == {"ok": True}
    assert calls == ["parse", "normalize", "apply", "write", "build"]


def test_success_response_json_uses_reloaded_effective_defaults(monkeypatch) -> None:
    monkeypatch.setattr(tgbot_usecases, "reload_settings", lambda: None)
    monkeypatch.setattr(
        tgbot_usecases,
        "get_settings",
        lambda: SimpleNamespace(TG_BOT_ALLOWED_USER_IDS=[1001, 1002], TG_BOT_INBOUND_ENABLED=True),
    )

    response = asyncio.run(
        tgbot_usecases._success_response(  # type: ignore[attr-defined]
            object(),
            wants_json=True,
            title="已保存",
            body="ok",
            new_env={},
        )
    )

    payload = json.loads(response.body)

    assert payload["ok"] is True
    assert payload["effective"] == {
        "TG_BOT_ALLOWED_USER_IDS": "[1001, 1002]",
        "TG_BOT_INBOUND_ENABLED": True,
    }


def test_config_json_delegates_to_snapshot_helpers(monkeypatch) -> None:
    calls: list[str] = []

    def fake_load_snapshot():  # type: ignore[no-untyped-def]
        calls.append("load")
        return "snapshot"

    async def fake_build(snapshot):  # type: ignore[no-untyped-def]
        calls.append("build")
        assert snapshot == "snapshot"
        return {"ok": True, "config": {}}

    monkeypatch.setattr(tgbot_usecases, "load_tgbot_settings_snapshot", fake_load_snapshot)
    monkeypatch.setattr(tgbot_usecases, "build_tgbot_config_response", fake_build)

    result = asyncio.run(tgbot_usecases.config_json("request"))  # type: ignore[arg-type]

    assert result == {"ok": True, "config": {}}
    assert calls == ["load", "build"]


def test_info_json_delegates_to_snapshot_helpers(monkeypatch) -> None:
    calls: list[str] = []

    def fake_load_snapshot(request, *, settings=None):  # type: ignore[no-untyped-def]
        calls.append("load")
        assert request == "request"
        assert settings == "settings"
        return "snapshot"

    async def fake_build(snapshot, *, http_client=None):  # type: ignore[no-untyped-def]
        calls.append("build")
        assert snapshot == "snapshot"
        assert http_client == "client"
        return {"ok": True, "bot": {}}

    monkeypatch.setattr(tgbot_usecases, "load_tgbot_info_snapshot", fake_load_snapshot)
    monkeypatch.setattr(tgbot_usecases, "build_tgbot_info_response", fake_build)

    result = asyncio.run(
        tgbot_usecases.info_json(  # type: ignore[arg-type]
            "request",
            http_client="client",
            settings="settings",
        )
    )

    assert result == {"ok": True, "bot": {}}
    assert calls == ["load", "build"]
