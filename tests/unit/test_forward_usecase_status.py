from __future__ import annotations

import sys
import time
from types import ModuleType, SimpleNamespace

from services.forward.usecases import ForwardUsecase


def test_get_status_keeps_bridge_ok_when_token_is_connected_and_timestamp_is_issue_time(
    monkeypatch,
) -> None:
    issue_timestamp = time.time() - 60

    monkeypatch.setattr(
        "services.forward.usecases.get_settings",
        lambda: SimpleNamespace(
            FORWARD_BRIDGE_ENABLED=True,
            MEDIAHELP_BASE="https://mediahelp.example",
            FORWARD_BRIDGE_ALLOW_NO_TOKEN=False,
            FORWARD_BRIDGE_TOKEN="token-value",
        ),
    )

    http_client_module = ModuleType("forward_bridge.http_client")
    http_client_module.have_token = lambda: True
    monkeypatch.setitem(sys.modules, "forward_bridge.http_client", http_client_module)

    state_module = ModuleType("forward_bridge.state")
    state_module.get_token_expiry = lambda: issue_timestamp
    monkeypatch.setitem(sys.modules, "forward_bridge.state", state_module)

    sub_cache_module = ModuleType("forward_bridge.sub_cache")
    sub_cache_module.get_cached_count = lambda: 0
    monkeypatch.setitem(sys.modules, "forward_bridge.sub_cache", sub_cache_module)

    status = ForwardUsecase().get_status()

    assert status.mh_connected is True
    assert status.token_expires == issue_timestamp
    assert status.bridge_ok is True
