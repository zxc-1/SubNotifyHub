from __future__ import annotations

import pytest

from tg_bot.features.cloud115 import persistence


@pytest.mark.asyncio
async def test_verify_cloud115_cookie_closes_client_after_success(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []

    class _Client:
        def __init__(self, cookie: str) -> None:
            events.append(f"init:{cookie}")

        async def get_downpath(self, *, force_refresh: bool = False) -> list[str]:
            events.append(f"get:{force_refresh}")
            return []

        async def close(self) -> None:
            events.append("close")

    monkeypatch.setattr(persistence, "Cloud115Client", _Client)

    ok, reason = await persistence.verify_cloud115_cookie_async("cookie")

    assert (ok, reason) == (True, "OK")
    assert events == ["init:cookie", "get:True", "close"]
