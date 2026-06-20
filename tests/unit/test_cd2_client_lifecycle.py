from __future__ import annotations

from typing import Any

import pytest


@pytest.mark.asyncio
async def test_submit_to_cd2_closes_transient_client_in_finally(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations import cd2_bridge

    seen: dict[str, Any] = {}

    class _Client:
        def __init__(self, cfg: Any) -> None:
            seen["cfg"] = cfg

        async def add_offline(self, *, magnet: str, save_path: str, title: str) -> dict[str, Any]:
            seen["add_offline"] = (magnet, save_path, title)
            return {"remote_task_id": "task-1"}

        async def aclose(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(cd2_bridge, "Cd2Client", _Client)

    result = await cd2_bridge.submit_to_cd2(
        magnet="magnet:?xt=urn:btih:abc",
        save_path="/downloads",
        title="Demo",
        mode="grpc",
        grpc_addr="127.0.0.1:19798",
        token="token",
    )

    assert result == {"remote_task_id": "task-1"}
    assert seen["add_offline"] == ("magnet:?xt=urn:btih:abc", "/downloads", "Demo")
    assert seen["closed"] is True
