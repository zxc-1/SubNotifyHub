from __future__ import annotations

import asyncio
import json
import sys
from types import ModuleType, SimpleNamespace

import pytest

from domain.events import SourceEvent
from domain.models import EmbyItem, LocalMeta, NotificationContent
from notifier.errors import PermanentNotifyError, RetryableNotifyError
from notifier.hooked_notifier import HookedNotifier
from notifier.notifiers.base import Notifier
from notifier.notifiers.composite import CompositeNotifier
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


def test_normalize_source_payload_uses_typed_event_item_raw_when_raw_payload_empty() -> None:
    event = SourceEvent(
        source="emby",
        raw={},
        library_name="Movies",
        library_id="lib-1",
        item_raw={"Id": "1", "Name": "Demo", "Type": "Movie"},
    )

    source_event, payload_dict, item_raw = pipeline_extract._normalize_source_payload(event)  # type: ignore[attr-defined]

    assert source_event is event
    assert item_raw == {"Id": "1", "Name": "Demo", "Type": "Movie"}
    assert payload_dict["Item"] == item_raw
    assert payload_dict["LibraryName"] == "Movies"
    assert payload_dict["LibraryId"] == "lib-1"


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


def test_telegram_notifier_ensure_caller_delegates_to_fallback_owner(monkeypatch) -> None:
    from notifier.telegram import telegram_fallback_caller

    notifier = TelegramNotifier(settings=SimpleNamespace(TG_BOT_TOKEN="token", TG_CHAT_ID="42", TG_PARSE_MODE="Markdown"))
    created: dict[str, object] = {}

    class _FakeCaller:
        def __init__(self, token: str, *, timeout: float) -> None:
            created["token"] = token
            created["timeout"] = timeout

    monkeypatch.setattr(telegram_fallback_caller, "LocalTelegramFallbackCaller", _FakeCaller)
    monkeypatch.setattr("notifier.telegram.telegram_notifier.get_timeout", lambda _category: 12.5)

    assert notifier._ensure_caller() is True
    assert isinstance(notifier._tg, _FakeCaller)
    assert created == {"token": "token", "timeout": 12.5}


@pytest.mark.asyncio
async def test_telegram_notifier_missing_config_fails_composite_require_all() -> None:
    notifier = TelegramNotifier(settings=SimpleNamespace(TG_BOT_TOKEN="", TG_CHAT_ID="", TG_PARSE_MODE=""))
    composite = CompositeNotifier([notifier], require_all=True)

    with pytest.raises(PermanentNotifyError, match="TG_BOT_TOKEN"):
        await composite.send(NotificationContent(text="demo"))


@pytest.mark.asyncio
async def test_composite_soft_parallel_keeps_success_when_one_channel_succeeds() -> None:
    sent: list[str] = []

    class _OkNotifier(Notifier):
        async def send(self, content: NotificationContent) -> None:
            sent.append(content.text or "")

    class _RetryableFailNotifier(Notifier):
        async def send(self, content: NotificationContent) -> None:
            raise RetryableNotifyError(f"temporary failure: {content.text}")

    composite = CompositeNotifier(
        [_OkNotifier(), _RetryableFailNotifier()],
        parallel=True,
        require_all=False,
    )

    await composite.send(NotificationContent(text="demo"))

    assert sent == ["demo"]


@pytest.mark.asyncio
async def test_hooked_notifier_does_not_fire_on_sent_when_telegram_config_missing() -> None:
    notifier = TelegramNotifier(settings=SimpleNamespace(TG_BOT_TOKEN="", TG_CHAT_ID="", TG_PARSE_MODE=""))
    sent: list[str] = []

    async def on_sent(content: NotificationContent) -> None:
        sent.append(content.text or "")

    hooked = HookedNotifier(notifier, on_sent=on_sent)

    with pytest.raises(PermanentNotifyError):
        await hooked.send(NotificationContent(text="demo"))

    assert sent == []


@pytest.mark.asyncio
async def test_local_telegram_fallback_caller_falls_back_to_local_httpx_and_closes_client(monkeypatch) -> None:
    from notifier.telegram.telegram_fallback_caller import LocalTelegramFallbackCaller

    calls: list[tuple[str, object]] = []

    class _FakeResponse:
        status_code = 200
        text = ""

        def json(self) -> dict[str, object]:
            return {"ok": True, "result": {"message_id": 1}}

    class _FakeLocalClient:
        async def post(self, url, *, json=None, data=None, files=None, timeout=None):  # type: ignore[no-untyped-def]
            calls.append(("post", {"url": url, "json": json, "data": data, "files": files, "timeout": timeout}))
            return _FakeResponse()

        async def aclose(self) -> None:
            calls.append(("aclose", None))

    async def fake_get_http_client():  # type: ignore[no-untyped-def]
        raise RuntimeError("shared unavailable")

    monkeypatch.setitem(sys.modules, "core.http", ModuleType("core.http"))
    monkeypatch.setattr(sys.modules["core.http"], "get_http_client", fake_get_http_client, raising=False)
    monkeypatch.setattr(
        "notifier.telegram.telegram_fallback_caller.httpx.AsyncClient",
        lambda **kwargs: _FakeLocalClient(),  # type: ignore[no-untyped-def]
    )

    caller = LocalTelegramFallbackCaller("token-1", timeout=9.5)

    result = await caller.call_json("sendMessage", params={"text": "hello"})

    assert result == {"ok": True, "result": {"message_id": 1}}
    assert calls[0][0] == "post"
    assert calls[1] == ("aclose", None)


@pytest.mark.asyncio
async def test_local_telegram_fallback_caller_preserves_status_for_json_error(monkeypatch) -> None:
    from notifier.telegram.telegram_fallback_caller import LocalTelegramFallbackCaller

    class _FakeResponse:
        status_code = 429
        text = '{"ok": false, "description": "Too Many Requests"}'

        def json(self) -> dict[str, object]:
            return {
                "ok": False,
                "error_code": 429,
                "description": "Too Many Requests",
                "parameters": {"retry_after": 3},
            }

    class _FakeSharedClient:
        async def post(self, url, *, json=None, data=None, files=None, timeout=None):  # type: ignore[no-untyped-def]
            del url, json, data, files, timeout
            return _FakeResponse()

    async def fake_get_http_client():  # type: ignore[no-untyped-def]
        return _FakeSharedClient()

    monkeypatch.setitem(sys.modules, "core.http", ModuleType("core.http"))
    monkeypatch.setattr(sys.modules["core.http"], "get_http_client", fake_get_http_client, raising=False)

    caller = LocalTelegramFallbackCaller("token-429")

    result = await caller.call_json("sendMessage", params={"text": "hello"})

    assert result["ok"] is False
    assert result["_status"] == 429
    assert result["parameters"] == {"retry_after": 3}


@pytest.mark.asyncio
async def test_local_telegram_fallback_caller_returns_text_fragment_when_response_is_not_json(monkeypatch) -> None:
    from notifier.telegram.telegram_fallback_caller import LocalTelegramFallbackCaller

    class _FakeResponse:
        status_code = 502
        text = "<html>bad gateway</html>"

        def json(self):  # type: ignore[no-untyped-def]
            raise ValueError("not json")

    class _FakeSharedClient:
        async def post(self, url, *, json=None, data=None, files=None, timeout=None):  # type: ignore[no-untyped-def]
            del url, json, data, files, timeout
            return _FakeResponse()

    async def fake_get_http_client():  # type: ignore[no-untyped-def]
        return _FakeSharedClient()

    monkeypatch.setitem(sys.modules, "core.http", ModuleType("core.http"))
    monkeypatch.setattr(sys.modules["core.http"], "get_http_client", fake_get_http_client, raising=False)

    caller = LocalTelegramFallbackCaller("token-2")

    result = await caller.call_json("sendMessage", params={"text": "hello"})

    assert result["ok"] is False
    assert result["_status"] == 502
    assert result["description"] == "<html>bad gateway</html>"


@pytest.mark.asyncio
async def test_local_telegram_fallback_caller_retries_without_parse_mode_when_tg_cannot_parse(monkeypatch) -> None:
    from notifier.telegram.telegram_fallback_caller import LocalTelegramFallbackCaller

    payloads: list[dict[str, object]] = []

    class _FakeResponse:
        def __init__(self, payload: dict[str, object], *, status_code: int = 200) -> None:
            self._payload = payload
            self.status_code = status_code
            self.text = json.dumps(payload)

        def json(self) -> dict[str, object]:
            return self._payload

    class _FakeSharedClient:
        def __init__(self) -> None:
            self._responses = [
                _FakeResponse({"ok": False, "description": "can't parse entities"}, status_code=400),
                _FakeResponse({"ok": True, "result": {"message_id": 2}}, status_code=200),
            ]

        async def post(self, url, *, json=None, data=None, files=None, timeout=None):  # type: ignore[no-untyped-def]
            del url, data, files, timeout
            payloads.append(dict(json or {}))
            return self._responses.pop(0)

    async def fake_get_http_client():  # type: ignore[no-untyped-def]
        return _FakeSharedClient()

    monkeypatch.setitem(sys.modules, "core.http", ModuleType("core.http"))
    monkeypatch.setattr(sys.modules["core.http"], "get_http_client", fake_get_http_client, raising=False)

    caller = LocalTelegramFallbackCaller("token-3")

    result = await caller.call_json("sendMessage", params={"text": "hello", "parse_mode": "Markdown"})

    assert result == {"ok": True, "result": {"message_id": 2}}
    assert payloads == [
        {"text": "hello", "parse_mode": "Markdown"},
        {"text": "hello"},
    ]


@pytest.mark.asyncio
async def test_telegram_transport_rejects_ok_true_when_http_status_is_5xx() -> None:
    from notifier.telegram.telegram_transport import TelegramTransport

    class _FakeCaller:
        async def call_json(self, method, *, params=None, files=None):  # type: ignore[no-untyped-def]
            del method, params, files
            return {"ok": True, "result": {"message_id": 1}, "_status": 502}

    transport = TelegramTransport(_FakeCaller())

    with pytest.raises(RetryableNotifyError):
        await transport.call("sendMessage", json_payload={"text": "hello"})


def test_telegram_notifier_build_send_chunks_delegates_to_pipeline_owner(monkeypatch) -> None:
    from notifier.telegram import telegram_send_pipeline

    notifier = TelegramNotifier(settings=SimpleNamespace(TG_BOT_TOKEN="token", TG_CHAT_ID="42", TG_PARSE_MODE="Markdown"))
    ctx = TelegramSendContext()
    called: dict[str, object] = {}

    def fake_build(context):  # type: ignore[no-untyped-def]
        called["ctx"] = context
        return "pipeline-ctx"

    monkeypatch.setattr(telegram_send_pipeline, "build_send_chunks", fake_build)

    assert notifier.build_send_chunks(ctx) == "pipeline-ctx"
    assert called == {"ctx": ctx}


def test_telegram_notifier_normalize_send_input_delegates_to_pipeline_owner(monkeypatch) -> None:
    from notifier.telegram import telegram_send_pipeline

    notifier = TelegramNotifier(settings=SimpleNamespace(TG_BOT_TOKEN="token", TG_CHAT_ID="42", TG_PARSE_MODE="Markdown"))
    called: dict[str, object] = {}

    def fake_normalize(instance, content):  # type: ignore[no-untyped-def]
        called["instance"] = instance
        called["content"] = content
        return "normalized-ctx"

    monkeypatch.setattr(notifier, "_has_required_config", lambda: True)
    monkeypatch.setattr(notifier, "_ensure_caller", lambda: True)
    monkeypatch.setattr(telegram_send_pipeline, "normalize_send_input", fake_normalize)

    content = NotificationContent(text="demo")

    assert notifier.normalize_send_input(content) == "normalized-ctx"
    assert called == {"instance": notifier, "content": content}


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
        "notifier.telegram.telegram_send_pipeline.build_text_chunks",
        lambda text, *, entities_char: [TextChunk(text="hello"), TextChunk(text="world")],  # type: ignore[no-untyped-def]
    )
    monkeypatch.setattr(
        "notifier.telegram.telegram_send_pipeline._build_image_candidates",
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


@pytest.mark.asyncio
async def test_telegram_notifier_try_primary_send_consumes_ctx_image_candidates(monkeypatch) -> None:
    from notifier.telegram import telegram_send_pipeline

    notifier = TelegramNotifier(settings=SimpleNamespace(TG_BOT_TOKEN="token", TG_CHAT_ID="42", TG_PARSE_MODE="Markdown"))
    ctx = TelegramSendContext(
        content=NotificationContent(text="hello"),
        formatted_text=FormattedText(
            plain_full_text="hello",
            entities_char_full=[],
            caption="hello",
            overflow="",
            caption_entities_char=[],
            overflow_entities_char=[],
        ),
        transport="transport",
        caption_entities=[],
        image_candidates=["snapshot-cover"],
        emby_host="emby.local",
    )
    called: dict[str, object] = {}

    async def fake_try_primary_send(instance, context):  # type: ignore[no-untyped-def]
        called["instance"] = instance
        called["context"] = context
        return True

    monkeypatch.setattr(telegram_send_pipeline, "try_primary_send", fake_try_primary_send)

    assert await notifier.try_primary_send(ctx) is True
    assert called == {"instance": notifier, "context": ctx}


@pytest.mark.asyncio
async def test_telegram_send_pipeline_try_primary_send_uses_ctx_image_candidate_snapshot(monkeypatch) -> None:
    from notifier.telegram import telegram_send_pipeline

    notifier = TelegramNotifier(settings=SimpleNamespace(TG_BOT_TOKEN="token", TG_CHAT_ID="42", TG_PARSE_MODE="Markdown"))
    ctx = TelegramSendContext(
        content=NotificationContent(text="hello", cover_url="https://img.example/real-cover.jpg"),
        formatted_text=FormattedText(
            plain_full_text="hello",
            entities_char_full=[],
            caption="hello",
            overflow="",
            caption_entities_char=[],
            overflow_entities_char=[],
        ),
        transport="transport",
        caption_entities=[],
        image_candidates=["snapshot-cover"],
        emby_host="emby.local",
    )
    seen: list[object] = []

    async def fake_try_send_candidate(instance, candidate, transport, formatted_text, caption_entities, *, emby_host):  # type: ignore[no-untyped-def]
        assert instance is notifier
        assert transport == "transport"
        assert formatted_text is ctx.formatted_text
        assert caption_entities == []
        assert emby_host == "emby.local"
        seen.append(candidate)
        return True

    monkeypatch.setattr(telegram_send_pipeline, "_try_send_candidate", fake_try_send_candidate)

    assert await telegram_send_pipeline.try_primary_send(notifier, ctx) is True
    assert seen == ["snapshot-cover"]
    assert ctx.sent_via == "photo"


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


def test_notification_worker_build_worker_state_delegates_to_context_owner(monkeypatch) -> None:
    from notifier import worker_context

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    called: dict[str, object] = {}

    def fake_build(payload):  # type: ignore[no-untyped-def]
        called["payload"] = payload
        return "state"

    monkeypatch.setattr(worker_context, "build_worker_state", fake_build)

    assert worker.build_worker_state({"event": "demo"}) == "state"
    assert called == {"payload": {"event": "demo"}}


def test_worker_context_build_worker_state_keeps_trace_kind_and_dedup_fields(monkeypatch) -> None:
    from notifier import worker_context

    monkeypatch.setattr(worker_context, "get_trace_id", lambda: "trace-cv")
    monkeypatch.setattr(worker_context, "get_kind", lambda: "kind-cv")
    monkeypatch.setattr(
        worker_context,
        "compute_enqueue_dedup",
        lambda payload, *, episode_strategy: ("dedup-1", "library.new", "sig-1"),  # type: ignore[no-untyped-def]
    )

    state = worker_context.build_worker_state({"event": "demo"})

    assert state.trace_id == "trace-cv"
    assert state.kind == "kind-cv"
    assert state.envelope is not None
    assert state.envelope.trace_id == "trace-cv"
    assert state.envelope.kind == "kind-cv"
    assert state.envelope.dedup_key == "dedup-1"
    assert state.envelope.event == "library.new"
    assert state.envelope.media_sig == "sig-1"
    assert state.dedup_key == "dedup-1"
    assert state.event == "library.new"
    assert state.media_sig == "sig-1"


def test_notification_worker_start_delegates_to_lifecycle_owner(monkeypatch) -> None:
    from notifier import worker_lifecycle

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    called: dict[str, object] = {}

    async def fake_start(worker_arg):  # type: ignore[no-untyped-def]
        called["worker"] = worker_arg

    monkeypatch.setattr(worker_lifecycle, "start", fake_start)

    asyncio.run(worker.start())

    assert called == {"worker": worker}


@pytest.mark.asyncio
async def test_worker_lifecycle_start_prunes_deadletters_and_spawns_workers(monkeypatch) -> None:
    from notifier import worker_lifecycle

    calls: list[str] = []

    async def fake_run_loop(_worker_id: int) -> None:
        return None

    class _DummyTask:
        def done(self) -> bool:
            return False

    def fake_create_task_logged(coro, *, name, log):  # type: ignore[no-untyped-def]
        del log
        calls.append(name)
        coro.close()
        return _DummyTask()

    monkeypatch.setattr(worker_lifecycle, "prune_deadletter_files", lambda: calls.append("prune"))
    monkeypatch.setattr(worker_lifecycle, "create_task_logged", fake_create_task_logged)
    monkeypatch.setattr(worker_lifecycle, "get_settings", lambda: SimpleNamespace(NOTIFIER_WORKER_CONCURRENCY=2))

    worker = SimpleNamespace(
        _workers=[],
        _stopped=True,
        _queue=SimpleNamespace(maxsize=8),
        _run_loop=fake_run_loop,
    )

    await worker_lifecycle.start(worker)

    assert worker._stopped is False
    assert len(worker._workers) == 2
    assert calls == ["prune", "notifier-worker-0", "notifier-worker-1"]


def test_notification_worker_stop_delegates_to_lifecycle_owner(monkeypatch) -> None:
    from notifier import worker_lifecycle

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    called: dict[str, object] = {}

    async def fake_stop(worker_arg):  # type: ignore[no-untyped-def]
        called["worker"] = worker_arg

    monkeypatch.setattr(worker_lifecycle, "stop", fake_stop)

    asyncio.run(worker.stop())

    assert called == {"worker": worker}


@pytest.mark.asyncio
async def test_worker_lifecycle_stop_cancels_workers_when_queue_full_and_cleans_delayed_tasks() -> None:
    from notifier import worker_lifecycle

    class _QueueFullStub:
        def put_nowait(self, _item) -> None:
            raise asyncio.QueueFull

        async def put(self, _item) -> None:
            raise RuntimeError("queue full")

    worker_task = asyncio.create_task(asyncio.sleep(60))
    delayed_task = asyncio.create_task(asyncio.sleep(60))
    worker = SimpleNamespace(
        _stopped=False,
        _queue=_QueueFullStub(),
        _sentinel=object(),
        _workers=[worker_task],
        _delayed_tasks={delayed_task},
    )

    await worker_lifecycle.stop(worker)

    assert worker._stopped is True
    assert worker._workers == []
    assert worker._delayed_tasks == set()
    assert worker_task.cancelled()
    assert delayed_task.cancelled()


@pytest.mark.asyncio
async def test_worker_lifecycle_stop_writes_deadletter_for_cancelled_delayed_retry(monkeypatch) -> None:
    from notifier import worker_lifecycle
    from notifier.worker_types import TaskEnvelope

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    env = TaskEnvelope(payload={"event": "demo"}, trace_id="trace-retry", kind="kind-retry", attempts=2)
    deadletters: list[tuple[str, TaskEnvelope, BaseException | None]] = []
    entered_sleep = asyncio.Event()

    async def fake_sleep(_seconds: float) -> None:
        entered_sleep.set()
        await asyncio.Event().wait()

    async def fake_write_deadletter_async(*, reason, env, exc=None):  # type: ignore[no-untyped-def]
        deadletters.append((reason, env, exc))

    monkeypatch.setattr("notifier.worker.asyncio.sleep", fake_sleep)
    monkeypatch.setattr(worker, "_write_deadletter_async", fake_write_deadletter_async)

    delayed_task = asyncio.create_task(worker._delayed_requeue(env, delay=30))
    worker._delayed_tasks = {delayed_task}

    await entered_sleep.wait()
    await worker_lifecycle.stop(worker)

    assert worker._stopped is True
    assert worker._delayed_tasks == set()
    assert len(deadletters) == 1
    assert deadletters[0][0] == "retry_requeue_worker_stopped"
    assert deadletters[0][1] is env
    assert deadletters[0][2] is not None
    assert deadletters[0][2].failure_stage == "notifier_worker"


@pytest.mark.asyncio
async def test_notification_worker_enqueue_with_backpressure_writes_deadletter_when_no_wait(monkeypatch) -> None:
    from notifier.worker_types import TaskEnvelope

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    env = TaskEnvelope(payload={"event": "demo"}, trace_id="trace-1", kind="kind-1")
    deadletters: list[tuple[str, TaskEnvelope, BaseException | None]] = []

    class _QueueFullStub:
        def put_nowait(self, _item) -> None:
            raise asyncio.QueueFull

        def qsize(self) -> int:
            return 3

        maxsize = 3

    async def fake_write_deadletter_async(*, reason, env, exc=None):  # type: ignore[no-untyped-def]
        deadletters.append((reason, env, exc))

    monkeypatch.setattr(worker, "_queue", _QueueFullStub())
    monkeypatch.setattr("notifier.worker.get_settings", lambda: SimpleNamespace(NOTIFIER_ENQUEUE_TIMEOUT=0))
    monkeypatch.setattr("notifier.worker.write_deadletter_async", fake_write_deadletter_async)

    result, success = await worker._enqueue_with_backpressure(env)

    assert success is False
    assert result.ok is False
    assert result.status == EnqueueStatus.QUEUE_FULL
    assert result.reason == "queue_full_no_wait"
    assert deadletters[0][0] == "queue_full_no_wait"
    assert deadletters[0][1] is env
    assert deadletters[0][2] is not None
    assert deadletters[0][2].failure_stage == "notifier_worker"


@pytest.mark.asyncio
async def test_notification_worker_enqueue_with_backpressure_writes_deadletter_when_wait_times_out(monkeypatch) -> None:
    from notifier.worker_types import TaskEnvelope

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    env = TaskEnvelope(payload={"event": "demo"}, trace_id="trace-1", kind="kind-1")
    deadletters: list[tuple[str, TaskEnvelope, BaseException | None]] = []

    class _QueueTimeoutStub:
        def put_nowait(self, _item) -> None:
            raise asyncio.QueueFull

        async def put(self, _item) -> None:
            await asyncio.sleep(60)

        def qsize(self) -> int:
            return 3

        maxsize = 3

    async def fake_write_deadletter_async(*, reason, env, exc=None):  # type: ignore[no-untyped-def]
        deadletters.append((reason, env, exc))

    monkeypatch.setattr(worker, "_queue", _QueueTimeoutStub())
    monkeypatch.setattr("notifier.worker.get_settings", lambda: SimpleNamespace(NOTIFIER_ENQUEUE_TIMEOUT=0.01))
    monkeypatch.setattr("notifier.worker.write_deadletter_async", fake_write_deadletter_async)

    result, success = await worker._enqueue_with_backpressure(env)

    assert success is False
    assert result.ok is False
    assert result.status == EnqueueStatus.QUEUE_FULL
    assert result.reason == "queue_full_timeout"
    assert deadletters[0][0] == "queue_full_timeout"
    assert deadletters[0][1] is env
    assert deadletters[0][2] is not None
    assert deadletters[0][2].failure_stage == "notifier_worker"


@pytest.mark.asyncio
async def test_notification_worker_delayed_requeue_writes_deadletter_when_queue_stays_full(monkeypatch) -> None:
    from notifier.worker_types import TaskEnvelope

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    env = TaskEnvelope(payload={"event": "demo"}, trace_id="trace-retry", kind="kind-retry", attempts=2)
    deadletters: list[tuple[str, TaskEnvelope, BaseException | None]] = []

    class _QueueStillFullStub:
        def put_nowait(self, _item) -> None:
            raise asyncio.QueueFull

        async def put(self, _item) -> None:
            raise RuntimeError("still full")

        def qsize(self) -> int:
            return 3

        maxsize = 3

    async def fake_write_deadletter_async(*, reason, env, exc=None):  # type: ignore[no-untyped-def]
        deadletters.append((reason, env, exc))

    monkeypatch.setattr(worker, "_queue", _QueueStillFullStub())
    monkeypatch.setattr(worker, "_write_deadletter_async", fake_write_deadletter_async)

    await worker._delayed_requeue(env, delay=0)

    assert deadletters[0][0] == "retry_requeue_queue_full"
    assert deadletters[0][1] is env
    assert deadletters[0][2] is not None
    assert deadletters[0][2].failure_stage == "notifier_worker"


@pytest.mark.asyncio
async def test_notification_worker_delayed_requeue_writes_deadletter_when_worker_stopped(monkeypatch) -> None:
    from notifier.worker_types import TaskEnvelope

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    worker._stopped = True
    env = TaskEnvelope(payload={"event": "demo"}, trace_id="trace-retry", kind="kind-retry", attempts=2)
    deadletters: list[tuple[str, TaskEnvelope, BaseException | None]] = []

    async def fake_write_deadletter_async(*, reason, env, exc=None):  # type: ignore[no-untyped-def]
        deadletters.append((reason, env, exc))

    monkeypatch.setattr(worker, "_write_deadletter_async", fake_write_deadletter_async)

    await worker._delayed_requeue(env, delay=0)

    assert len(deadletters) == 1
    assert deadletters[0][0] == "retry_requeue_worker_stopped"
    assert deadletters[0][1] is env
    assert deadletters[0][2] is not None
    assert deadletters[0][2].failure_stage == "notifier_worker"


@pytest.mark.asyncio
async def test_notification_worker_retry_schedule_failure_deadletters_before_ack(monkeypatch) -> None:
    from notifier.worker_types import TaskEnvelope

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    env = TaskEnvelope(payload={"event": "demo"}, trace_id="trace-retry", kind="kind-retry", attempts=0)
    deadletters: list[tuple[str, TaskEnvelope, BaseException | None]] = []

    def fake_create_task_logged(coro, **_kwargs):  # type: ignore[no-untyped-def]
        coro.close()
        raise RuntimeError("loop closing")

    async def fake_write_deadletter_async(*, reason, env, exc=None):  # type: ignore[no-untyped-def]
        deadletters.append((reason, env, exc))

    monkeypatch.setattr("notifier.worker.create_task_logged", fake_create_task_logged)
    monkeypatch.setattr(worker, "_write_deadletter_async", fake_write_deadletter_async)

    await worker._schedule_retry(
        exc=RetryableNotifyError("temporary failure"),
        payload=env.payload,
        env=env,
        trace_id=env.trace_id,
        kind=env.kind,
        attempts=1,
        max_attempts=3,
        base_backoff=0,
    )

    assert len(deadletters) == 1
    assert deadletters[0][0] == "retry_schedule_failed"
    assert deadletters[0][1] is env
    assert deadletters[0][2] is not None
    assert deadletters[0][2].failure_stage == "notifier_worker"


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


def test_notification_worker_run_loop_recovery_deadletter_keeps_failure_stage(monkeypatch) -> None:
    from notifier.worker_types import TaskEnvelope

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    sentinel = object()
    payload = {"event": "demo", "_trace_id": "trace-1", "_kind": "kind-1"}
    worker._sentinel = sentinel
    written: list[tuple[str, TaskEnvelope, BaseException]] = []

    items = iter([payload, sentinel])

    async def fake_load_next_envelope(worker_id):  # type: ignore[no-untyped-def]
        del worker_id
        return next(items)

    async def fake_process(item, *, worker_id):  # type: ignore[no-untyped-def]
        del worker_id
        if item is sentinel:
            return True
        raise RuntimeError("boom")

    async def fake_handle_handler_failure(exc, *, payload, env, trace_id, kind):  # type: ignore[no-untyped-def]
        del exc, payload, env, trace_id, kind
        raise RuntimeError("recovery failed")

    async def fake_write_deadletter_async(*, reason, env, exc):  # type: ignore[no-untyped-def]
        written.append((reason, env, exc))

    async def fake_ack(item):  # type: ignore[no-untyped-def]
        del item

    monkeypatch.setattr(worker, "load_next_envelope", fake_load_next_envelope)
    monkeypatch.setattr(worker, "process_envelope", fake_process)
    monkeypatch.setattr(worker, "_handle_handler_failure", fake_handle_handler_failure)
    monkeypatch.setattr(worker, "_write_deadletter_async", fake_write_deadletter_async)
    monkeypatch.setattr(worker, "acknowledge_envelope", fake_ack)

    asyncio.run(worker._run_loop(8))

    assert written[0][0] == "worker_loop_unexpected"
    assert written[0][1].trace_id == "trace-1"
    assert written[0][2].failure_stage == "notifier_worker"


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


def test_tgbot_config_payload_respects_string_false_bool_settings() -> None:
    settings = SimpleNamespace(
        TG_BOT_TOKEN="",
        TG_CHAT_ID="",
        TG_BOT_MODE="polling",
        TG_BOT_POLL_TIMEOUT=25,
        TG_BOT_POLL_DROP_PENDING_UPDATES="false",
        TG_BOT_WEBHOOK_URL="",
        TG_BOT_WEBHOOK_SECRET="",
        TG_BOT_WEBHOOK_DROP_PENDING="false",
        TG_BOT_WEBHOOK_RETURN_OK="false",
        TG_BOT_JOB_ENABLED="false",
        TG_BOT_INBOUND_ENABLED="false",
        TG_BOT_OUTBOX_ENABLED="false",
        TG_PARSE_MODE="Markdown",
        TG_BOT_RATE_LIMIT=80,
        TG_BOT_ALLOWED_USER_IDS="",
        CLOUD115_COOKIE="",
        CLOUD115_QR_APP="alipaymini",
        CLOUD115_DUP_MODE="",
        CLOUD115_DUP_WINDOW_MINUTES=10,
        CLOUD115_HEALTHCHECK_ENABLED="false",
        CLOUD115_POLL_ON_SUBMIT="false",
        TG_BOT_FEATURES="",
        TG_BOT_FEATURES_DISABLED="",
    )

    payload = asyncio.run(tgbot_usecases.build_tgbot_config_response(settings))["config"]

    for key in (
        "poll_drop_pending",
        "webhook_drop_pending",
        "webhook_return_ok",
        "job_enabled",
        "inbound_enabled",
        "outbox_enabled",
        "cloud115_health_enabled",
        "cloud115_poll_on_submit",
    ):
        assert payload[key] is False


def test_tgbot_config_payload_parses_allowed_user_ids_json_array_string() -> None:
    settings = SimpleNamespace(
        TG_BOT_ALLOWED_USER_IDS="[1001, 1002]",
        TG_BOT_FEATURES="",
        TG_BOT_FEATURES_DISABLED="",
    )

    payload = asyncio.run(tgbot_usecases.build_tgbot_config_response(settings))["config"]

    assert payload["allowed_user_ids"] == [1001, 1002]


def test_tgbot_config_payload_falls_back_to_legacy_alias_when_current_alias_blank() -> None:
    settings = SimpleNamespace(
        TG_RATE_LIMIT_MS="",
        TG_BOT_RATE_LIMIT=250,
        TG_OUTBOX_ENABLED="",
        TG_BOT_OUTBOX_ENABLED="false",
        TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR="",
        TG_BOT_WEBHOOK_RETURN_OK="false",
        TG_BOT_ALLOWED_USER_IDS="",
        TG_BOT_FEATURES="",
        TG_BOT_FEATURES_DISABLED="",
    )

    payload = asyncio.run(tgbot_usecases.build_tgbot_config_response(settings))["config"]

    assert payload["rate_limit"] == 250
    assert payload["outbox_enabled"] is False
    assert payload["webhook_return_ok"] is False


def test_tgbot_config_payload_reads_current_runtime_keys() -> None:
    settings = SimpleNamespace(
        TG_RATE_LIMIT_MS=123,
        TG_OUTBOX_ENABLED=False,
        TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR=False,
        TG_BOT_ALLOWED_USER_IDS="",
        TG_BOT_FEATURES="",
        TG_BOT_FEATURES_DISABLED="",
    )

    payload = asyncio.run(tgbot_usecases.build_tgbot_config_response(settings))["config"]

    assert payload["rate_limit"] == 123
    assert payload["outbox_enabled"] is False
    assert payload["webhook_return_ok"] is False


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
