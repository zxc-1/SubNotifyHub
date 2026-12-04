from __future__ import annotations

from types import SimpleNamespace

import pytest

from integrations import cd2_client, cd2_offline_flow


async def _already_connected() -> None:
    return None


@pytest.mark.asyncio
async def test_add_offline_cloudapi_accepts_sync_add_response() -> None:
    class CloudApi:
        def add_offline(self, payload: dict[str, object], async_: bool = False):
            assert payload["urls"] == ["magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"]
            assert payload["savePath"] == "/downloads"
            return {"ok": True, "taskId": "task-1"}

    client = SimpleNamespace(
        cfg=SimpleNamespace(mode="cloudapi", default_dir="", auto_mkdir=False),
        _client=CloudApi(),
        aconnect=_already_connected,
    )

    out = await cd2_offline_flow.add_offline(
        client,
        "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
        "/downloads",
        "Demo",
    )

    assert out == {"ok": True, "task_id": "task-1"}


def test_build_add_offline_out_rejects_explicit_failed_response_with_task_id() -> None:
    with pytest.raises(cd2_client.Cd2Error, match="cd2_add_offline_failed"):
        cd2_offline_flow.build_add_offline_out({"success": False, "taskId": "task-1"})
