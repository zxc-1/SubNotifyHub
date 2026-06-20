from __future__ import annotations

from typing import Any

import pytest

from forward_bridge import notifications


@pytest.mark.asyncio
async def test_notify_mediahelp_ignores_notify_context_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    emitted: list[Any] = []

    class FakePayload:
        def __init__(self, *, event: str, data: dict[str, Any], ts: str) -> None:
            self.event = event
            self.data = data
            self.ts = ts

    def get_notify_ctx_raises() -> dict[str, Any]:
        raise RuntimeError("notify context unavailable")

    monkeypatch.setattr(notifications, "MediaHelpNotifyPayload", FakePayload)
    monkeypatch.setattr(notifications, "emit_mediahelp_event", emitted.append)
    monkeypatch.setattr(notifications, "get_notify_ctx", get_notify_ctx_raises)

    await notifications.notify_mediahelp("mediahelp_debug", {"title": "Demo [Show]"})

    assert len(emitted) == 1
    assert emitted[0].event == "mediahelp_debug"
    assert emitted[0].data == {"title": "Demo  Show "}


@pytest.mark.asyncio
async def test_notify_mediahelp_warns_when_emit_result_not_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    class FakePayload:
        def __init__(self, *, event: str, data: dict[str, Any], ts: str) -> None:
            self.event = event
            self.data = data
            self.ts = ts

    class FakeEmitResult:
        accepted = False
        skipped = False
        reason = "mediahelp_enqueue_unavailable"
        enqueue_status = None

    class FakeBiz:
        def warn_once(self, *args: Any, **kwargs: Any) -> None:
            warnings.append((args, kwargs))

    monkeypatch.setattr(notifications, "MediaHelpNotifyPayload", FakePayload)
    monkeypatch.setattr(notifications, "emit_mediahelp_event", lambda _payload: FakeEmitResult())
    monkeypatch.setattr(notifications, "biz", FakeBiz())

    await notifications.notify_mediahelp("mediahelp_debug", {"title": "Demo"})

    assert warnings
    assert warnings[0][1]["reason"] == "mediahelp_enqueue_unavailable"


@pytest.mark.asyncio
async def test_notify_mediahelp_does_not_warn_when_emit_result_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    class FakePayload:
        def __init__(self, *, event: str, data: dict[str, Any], ts: str) -> None:
            self.event = event
            self.data = data
            self.ts = ts

    class FakeEmitResult:
        accepted = False
        skipped = True
        reason = "mediahelp_send_skipped"
        enqueue_status = None

    class FakeBiz:
        def warn_once(self, *args: Any, **kwargs: Any) -> None:
            warnings.append((args, kwargs))

    monkeypatch.setattr(notifications, "MediaHelpNotifyPayload", FakePayload)
    monkeypatch.setattr(notifications, "emit_mediahelp_event", lambda _payload: FakeEmitResult())
    monkeypatch.setattr(notifications, "biz", FakeBiz())

    await notifications.notify_mediahelp("mediahelp_sub_execute_ok", {"title": "Demo"})

    assert warnings == []
