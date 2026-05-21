from __future__ import annotations

import pytest

from services.netdisk_rapid.models import DetectedShare, TemporaryResourceRecord
from services.netdisk_rapid.openlist_client import OpenListHttpApiClient, OpenListPage

pytestmark = pytest.mark.asyncio


class FakeResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload
        self.status_code = 200
        self.headers = {}

    def json(self) -> dict[str, object]:
        return self._payload

    def raise_for_status(self) -> None:
        return None


class FakeHttp:
    def __init__(self) -> None:
        self.posts = []

    def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
        self.posts.append((url, json, headers))
        if url.endswith("/api/fs/list"):
            return FakeResponse({"code": 200, "data": {"content": [{"name": "a.bin", "path": "/a.bin", "size": 1}], "total": 2}})
        if url.endswith("/api/fs/get"):
            return FakeResponse({"code": 200, "data": {"name": "a.bin", "path": json["path"], "size": 1, "raw_url": "https://download/a"}})
        if url.endswith("/api/fs/link"):
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "header": {"X": "1"}, "expire": 123}})
        if url.endswith("/api/admin/storage/create"):
            return FakeResponse({"code": 200, "data": {"id": "storage-id", "mount_path": "/tmp/qid"}})
        if url.endswith("/api/admin/storage/delete"):
            return FakeResponse({"code": 200, "data": {}})
        return FakeResponse({"code": 200, "data": {}})


async def test_openlist_http_client_sends_token_in_header_and_pages_list_path() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    page = await client.list_path("/movies", page=1, per_page=1)

    assert isinstance(page, OpenListPage)
    assert page.has_more is True
    assert page.items[0]["path"] == "/a.bin"
    assert http.posts[0][2] == {"Authorization": "openlist-token"}
    assert "openlist-token" not in str(http.posts[0][1])


async def test_openlist_http_client_creates_and_deletes_dynamic_storage() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    temporary = await client.create_temporary_storage(detected)
    await client.delete_temporary_storage(temporary)

    assert isinstance(temporary, TemporaryResourceRecord)
    assert temporary.mount_path == "/tmp/qid"
    assert http.posts[-1][0].endswith("/api/admin/storage/delete")
