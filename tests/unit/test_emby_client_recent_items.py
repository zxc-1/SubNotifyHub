from __future__ import annotations

from datetime import timezone
from typing import Any

import pytest

from core.time_utils import utc_now
from integrations.emby.client import EmbyClient, EmbyConfig

pytestmark = pytest.mark.asyncio


class _Resp:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> Any:
        return self._payload


async def test_recent_items_falls_back_to_global_items_when_first_user_has_no_library(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = utc_now().replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    calls: list[str] = []

    class Http:
        async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> _Resp:  # noqa: ARG002
            calls.append(url)
            if url.endswith("/Users"):
                return _Resp([{"Id": "empty-user", "Name": "601"}])
            if url.endswith("/Users/empty-user/Items"):
                return _Resp({"Items": [], "TotalRecordCount": 0})
            if url.endswith("/Items"):
                return _Resp(
                    {
                        "Items": [
                            {
                                "Id": "movie-1",
                                "Name": "全局最近入库",
                                "Type": "Movie",
                                "DateCreated": now,
                            }
                        ],
                        "TotalRecordCount": 1,
                    }
                )
            raise AssertionError(f"unexpected url: {url}")

    async def _http() -> Http:
        return Http()

    monkeypatch.setattr("core.http.get_http_client", _http)

    client = EmbyClient(logger=None)
    items = await client.recent_items(EmbyConfig(base_url="http://emby:8096", api_key="k"), days=3650, limit=12)

    assert [item["Name"] for item in items] == ["全局最近入库"]
    assert calls == [
        "http://emby:8096/Users",
        "http://emby:8096/Users/empty-user/Items",
        "http://emby:8096/Items",
    ]
