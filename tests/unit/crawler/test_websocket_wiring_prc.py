from __future__ import annotations

from types import SimpleNamespace

from crawler import websocket_wiring
from crawler.runs import store as runs_store


def test_crawler_websocket_wiring_treats_false_string_enabled_as_disabled(monkeypatch) -> None:
    runs_store._on_run_status_change = None
    monkeypatch.setattr(
        "settings.runtime.get_settings",
        lambda: SimpleNamespace(WEBSOCKET_ENABLED="false"),
    )

    websocket_wiring.wire_crawler_realtime_push()

    assert runs_store._on_run_status_change is None
