from __future__ import annotations

from notifier import mediahelp_notify
from notifier.mediahelp.models import MediaHelpNotifyPayload


def test_emit_mediahelp_event_does_not_enqueue_skipped_event(monkeypatch) -> None:
    calls: list[object] = []

    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", None)
    mediahelp_notify.set_enqueue_func(calls.append)

    result = mediahelp_notify.emit_mediahelp_event(MediaHelpNotifyPayload(event="mediahelp_sub_execute_ok", data={"title": "Demo"}))

    assert result.skipped is True
    assert result.accepted is False
    assert result.reason == "mediahelp_send_skipped"
    assert calls == []
