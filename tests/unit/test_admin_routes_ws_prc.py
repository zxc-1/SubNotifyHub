from __future__ import annotations

from types import SimpleNamespace

import admin.routes_ws as routes_ws


def test_websocket_enabled_treats_false_string_as_disabled(monkeypatch) -> None:
    monkeypatch.setattr(
        "settings.runtime.get_settings",
        lambda: SimpleNamespace(WEBSOCKET_ENABLED="false"),
    )

    assert routes_ws._websocket_enabled() is False
