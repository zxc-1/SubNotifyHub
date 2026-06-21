from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg_bot.features.cloud115 import browser_flow


@pytest.mark.asyncio
async def test_fetch_child_folders_defaults_corrupt_timeout_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class _Client:
        def __init__(self, cookie: str, *, timeout: float) -> None:
            seen.update({"cookie": cookie, "timeout": timeout})

        async def list_child_folders(self, current_cid: int, *, offset: int, limit: int):
            seen.update({"current_cid": current_cid, "offset": offset, "limit": limit})
            return [SimpleNamespace(file_id=1, name="A")], 1

        async def close(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(browser_flow, "get_settings", lambda: SimpleNamespace(CLOUD115_API_TIMEOUT_SEC="oops"))
    monkeypatch.setattr(browser_flow, "Cloud115Client", _Client)

    folders, total = await browser_flow.fetch_child_folders(cookie="cookie", current_cid=2, offset=3, page=4)

    assert folders[0].name == "A"
    assert total == 1
    assert seen == {"cookie": "cookie", "timeout": 30.0, "current_cid": 2, "offset": 3, "limit": 4, "closed": True}
