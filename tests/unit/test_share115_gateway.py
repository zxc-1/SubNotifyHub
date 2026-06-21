import asyncio
from types import ModuleType, SimpleNamespace

from integrations.share115_gateway import DefaultShare115Gateway


def test_resolve_best_video_for_share_uses_defaults_for_dirty_numeric_inputs(monkeypatch) -> None:
    calls = {}

    class _FakeClient:
        def __init__(self, *, cookie: str) -> None:
            calls["cookie"] = cookie

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args) -> None:
            return None

    async def _fake_resolve(client, **kwargs):
        calls["client"] = client
        calls["kwargs"] = kwargs
        return {"ok": True, "filename": "Demo.mkv"}

    fake_share115 = ModuleType("integrations.share115")
    fake_share115.Share115Client = _FakeClient
    fake_share115.resolve_best_video_for_share = _fake_resolve
    monkeypatch.setitem(__import__("sys").modules, "integrations.share115", fake_share115)

    gateway = DefaultShare115Gateway(settings=SimpleNamespace(CLOUD115_COOKIE=" cookie "))

    result = asyncio.run(
        gateway.resolve_best_video_for_share(
            share_code="sc",
            receive_code="",
            max_depth="dirty",
            max_dir_scans=None,
        )
    )

    assert result == {"ok": True, "filename": "Demo.mkv"}
    assert calls["cookie"] == "cookie"
    assert calls["kwargs"] == {
        "share_code": "sc",
        "receive_code": None,
        "max_depth": 3,
        "max_dir_scans": 10,
    }
