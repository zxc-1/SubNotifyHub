from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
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


class CreateFailureHttp(FakeHttp):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__()
        self.error_code = error_code
        self.message = message

    def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
        self.posts.append((url, json, headers))
        return FakeResponse({"code": 400, "error_code": self.error_code, "message": self.message, "data": {}})


async def test_create_storage_preserves_structured_provider_not_configured() -> None:
    client = OpenListHttpApiClient(
        base_url="https://openlist.example", token="token", http_client=CreateFailureHttp("OPENLIST_PROVIDER_NOT_CONFIGURED", "driver is not configured")
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await client.create_temporary_storage(DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high"))

    assert exc.value.code == "OPENLIST_PROVIDER_NOT_CONFIGURED"


async def test_create_storage_maps_unknown_machine_code_to_create_failed() -> None:
    client = OpenListHttpApiClient(
        base_url="https://openlist.example", token="token", http_client=CreateFailureHttp("UPSTREAM_CREATE_REJECTED", "create rejected")
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await client.create_temporary_storage(DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high"))

    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED"


async def test_openlist_http_client_sends_token_in_header_and_pages_list_path() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    page = await client.list_path("/movies", page=1, per_page=1)

    assert isinstance(page, OpenListPage)
    assert page.has_more is True
    assert page.items[0]["path"] == "/a.bin"
    assert http.posts[0][2] == {"Authorization": "openlist-token"}
    assert "openlist-token" not in str(http.posts[0][1])


async def test_openlist_http_client_strips_path_request_values() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    await client.get_path_item(" /movies/a.mkv ")
    await client.list_path(" /movies ")
    await client.get_link(" /movies/a.mkv ")

    assert http.posts[0][1]["path"] == "/movies/a.mkv"
    assert http.posts[1][1]["path"] == "/movies"
    assert http.posts[2][1]["path"] == "/movies/a.mkv"


async def test_openlist_get_path_item_rejects_blank_path_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_path_item("  ")

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "path" in exc.value.message
    assert http.posts == []


async def test_openlist_get_path_item_rejects_nonstring_path_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_path_item(True)

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "path" in exc.value.message
    assert http.posts == []


async def test_openlist_get_share_item_rejects_blank_share_id_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_share_item("  ", None)

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "share_id" in exc.value.message
    assert http.posts == []


async def test_openlist_get_share_item_rejects_nonstring_share_id_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_share_item(True, None)

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "share_id" in exc.value.message
    assert http.posts == []


async def test_openlist_get_share_item_strips_share_id() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    await client.get_share_item(" share-id ", None)

    assert http.posts[0][1] == {"share_id": "share-id"}


async def test_openlist_get_share_item_ignores_blank_entry_path() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    await client.get_share_item("share-id", None, "  ")

    assert http.posts[0][1] == {"share_id": "share-id"}


async def test_openlist_get_share_item_ignores_blank_password() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    await client.get_share_item("share-id", "  ", "/entry")

    assert http.posts[0][1] == {"share_id": "share-id", "path": "/entry"}


async def test_openlist_get_share_item_strips_password() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    await client.get_share_item("share-id", " pw ", "/entry")

    assert http.posts[0][1] == {"share_id": "share-id", "password": "pw", "path": "/entry"}


async def test_openlist_get_share_item_strips_entry_path() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    await client.get_share_item("share-id", None, " /entry ")

    assert http.posts[0][1] == {"share_id": "share-id", "path": "/entry"}


async def test_openlist_get_share_item_rejects_nonstring_password_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_share_item("share-id", True, "/entry")

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "password" in exc.value.message
    assert http.posts == []


async def test_openlist_get_share_item_rejects_nonstring_entry_path_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_share_item("share-id", None, True)

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "entry_path" in exc.value.message
    assert http.posts == []


async def test_openlist_list_path_rejects_blank_path_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("  ")

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "path" in exc.value.message
    assert http.posts == []


async def test_openlist_list_path_rejects_nonstring_path_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path(True)

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "path" in exc.value.message
    assert http.posts == []


async def test_openlist_list_path_rejects_zero_page_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies", page=0)

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "page" in exc.value.message
    assert http.posts == []


async def test_openlist_list_path_rejects_boolean_page_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies", page=True)

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "page" in exc.value.message
    assert http.posts == []


async def test_openlist_list_path_rejects_noninteger_page_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies", page="1")

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "page" in exc.value.message
    assert http.posts == []


async def test_openlist_list_path_rejects_zero_per_page_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies", per_page=0)

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "per_page" in exc.value.message
    assert http.posts == []


async def test_openlist_list_path_rejects_boolean_per_page_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies", per_page=True)

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "per_page" in exc.value.message
    assert http.posts == []


async def test_openlist_list_path_rejects_noninteger_per_page_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies", per_page="100")

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "per_page" in exc.value.message
    assert http.posts == []


async def test_openlist_list_path_rejects_nonnumeric_total_with_domain_error() -> None:
    class TotalHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"content": [], "total": "abc"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=TotalHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies")

    assert exc.value.code == "OPENLIST_RESPONSE_INVALID"
    assert "total" in exc.value.message
    assert "openlist-token" not in str(exc.value)


async def test_openlist_list_path_rejects_boolean_total_with_domain_error() -> None:
    class TotalHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"content": [], "total": False}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=TotalHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies")

    assert exc.value.code == "OPENLIST_RESPONSE_INVALID"
    assert "total" in exc.value.message


async def test_openlist_list_path_rejects_negative_total_with_domain_error() -> None:
    class TotalHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"content": [], "total": -1}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=TotalHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies")

    assert exc.value.code == "OPENLIST_RESPONSE_INVALID"
    assert "total" in exc.value.message


async def test_openlist_list_path_rejects_float_total_with_domain_error() -> None:
    class TotalHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"content": [], "total": 1.5}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=TotalHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies")

    assert exc.value.code == "OPENLIST_RESPONSE_INVALID"
    assert "total" in exc.value.message


async def test_openlist_list_path_rejects_structured_total_with_domain_error() -> None:
    class TotalHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"content": [], "total": {"value": 1}}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=TotalHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies")

    assert exc.value.code == "OPENLIST_RESPONSE_INVALID"
    assert "total" in exc.value.message


async def test_openlist_api_boolean_false_code_is_not_success() -> None:
    class FailedHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": False, "message": "denied token=openlist-token", "data": {"path": "/a.bin"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=FailedHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_path_item("/a.bin")

    assert exc.value.code == "OPENLIST_API_FAILED"
    assert "openlist-token" not in str(exc.value)


async def test_openlist_api_ignores_structured_message_and_uses_msg() -> None:
    class FailedHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 500, "message": {"error": "dirty"}, "msg": "fallback denied"})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=FailedHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_path_item("/a.bin")

    assert exc.value.code == "OPENLIST_API_FAILED"
    assert exc.value.message == "fallback denied"


async def test_openlist_list_path_rejects_non_object_content_items() -> None:
    class ContentHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"content": ["bad"], "total": 1}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=ContentHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies")

    assert exc.value.code == "OPENLIST_RESPONSE_INVALID"
    assert "content" in exc.value.message


async def test_openlist_list_path_rejects_empty_object_content_payload() -> None:
    class ContentHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"content": {}, "total": 0}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=ContentHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_path("/movies")

    assert exc.value.code == "OPENLIST_RESPONSE_INVALID"
    assert "content" in exc.value.message


async def test_openlist_list_path_ignores_boolean_content_and_uses_items() -> None:
    class ContentHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "content": True,
                        "items": [{"name": "fallback.bin", "path": "/fallback.bin", "size": 1}],
                        "total": 1,
                    },
                }
            )

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=ContentHttp())

    page = await client.list_path("/movies")

    assert page.items[0]["path"] == "/fallback.bin"


async def test_openlist_list_path_ignores_nonlist_content_and_uses_items() -> None:
    class ContentHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "content": {"dirty": True},
                        "items": [{"name": "fallback.bin", "path": "/fallback.bin", "size": 1}],
                        "total": 1,
                    },
                }
            )

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=ContentHttp())

    page = await client.list_path("/movies")

    assert page.items[0]["path"] == "/fallback.bin"


async def test_openlist_list_path_ignores_dirty_content_items_and_uses_items_alias() -> None:
    class ContentHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "content": ["dirty"],
                        "items": [{"name": "fallback.bin", "path": "/fallback.bin", "size": 1}],
                        "total": 1,
                    },
                }
            )

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=ContentHttp())

    page = await client.list_path("/movies")

    assert page.items[0]["path"] == "/fallback.bin"


async def test_openlist_get_link_rejects_blank_path_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_link("  ")

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "path" in exc.value.message
    assert http.posts == []


async def test_openlist_get_link_rejects_nonstring_path_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_link(True)

    assert exc.value.code == "OPENLIST_REQUEST_INVALID"
    assert "path" in exc.value.message
    assert http.posts == []


async def test_openlist_get_link_rejects_non_string_url_payload() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": {"href": "https://download/a"}}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_link("/movies/a.mkv")

    assert exc.value.code == "SOURCE_LINK_REFRESH_FAILED"


async def test_openlist_get_link_ignores_boolean_url_and_uses_raw_url() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": True, "raw_url": "https://download/raw"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.url == "https://download/raw"


async def test_openlist_get_link_ignores_nonstring_url_and_uses_raw_url() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": ["dirty"], "raw_url": "https://download/raw"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.url == "https://download/raw"


async def test_openlist_get_link_ignores_blank_url_and_uses_raw_url() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "  ", "raw_url": "https://download/raw"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.url == "https://download/raw"


async def test_openlist_get_link_rejects_non_object_headers_payload() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "header": ["bad"]}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_link("/movies/a.mkv")

    assert exc.value.code == "SOURCE_LINK_REFRESH_FAILED"
    assert "headers" in exc.value.message


async def test_openlist_get_link_ignores_non_object_header_and_uses_headers_alias() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "header": ["bad"], "headers": {"X": "1"}}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.headers == {"X": "1"}


async def test_openlist_get_link_ignores_boolean_header_values() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "header": {"Authorization": True, "X": "1"}}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.headers == {"X": "1"}


async def test_openlist_get_link_ignores_nonstring_header_values() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "header": {"Authorization": ["bad"], "X": "1"}}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.headers == {"X": "1"}


async def test_openlist_get_link_ignores_boolean_header_keys() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "header": {True: "secret", "X": "1"}}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.headers == {"X": "1"}


async def test_openlist_get_link_ignores_nonstring_header_keys() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "header": {("bad",): "secret", "X": "1"}}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.headers == {"X": "1"}


async def test_openlist_get_link_ignores_blank_header_keys() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "header": {"  ": "secret", "X": "1"}}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.headers == {"X": "1"}


async def test_openlist_get_link_strips_header_keys() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "header": {" X-Token ": "1"}}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.headers == {"X-Token": "1"}


async def test_openlist_get_link_parses_string_expire_seconds() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "expire": "60"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    before = datetime.now(UTC)
    link = await client.get_link("/movies/a.mkv")
    after = datetime.now(UTC)

    assert link.expires_at is not None
    assert before + timedelta(seconds=59) <= link.expires_at <= after + timedelta(seconds=61)


async def test_openlist_get_link_ignores_boolean_expire_and_uses_expires_at() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "url": "https://download/a",
                        "expire": True,
                        "expires_at": "2030-01-02T03:04:05+00:00",
                    },
                }
            )

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.expires_at == datetime.fromisoformat("2030-01-02T03:04:05+00:00")


async def test_openlist_get_link_ignores_boolean_expires_at() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"url": "https://download/a", "expires_at": True}})

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.expires_at is None


async def test_openlist_get_link_ignores_nonstring_expire_and_uses_expires_at() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "url": "https://download/a",
                        "expire": ["dirty"],
                        "expires_at": "2030-01-02T03:04:05+00:00",
                    },
                }
            )

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.expires_at == datetime.fromisoformat("2030-01-02T03:04:05+00:00")


async def test_openlist_get_link_ignores_malformed_expire_and_uses_expires_at() -> None:
    class LinkHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "url": "https://download/a",
                        "expire": "not-a-date",
                        "expires_at": "2030-01-02T03:04:05+00:00",
                    },
                }
            )

    client = OpenListHttpApiClient(base_url="https://openlist.example/", token="openlist-token", http_client=LinkHttp())

    link = await client.get_link("/movies/a.mkv")

    assert link.expires_at == datetime.fromisoformat("2030-01-02T03:04:05+00:00")


async def test_openlist_create_temporary_storage_rejects_non_string_mount_path() -> None:
    class StorageHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"id": "storage-id", "mount_path": {"path": "/tmp/qid"}}})

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=StorageHttp())
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    with pytest.raises(NetdiskRapidError) as exc:
        await client.create_temporary_storage(detected)

    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED"
    assert "mount_path" in exc.value.message


async def test_openlist_create_temporary_storage_rejects_non_string_resource_id() -> None:
    class StorageHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"id": {"value": "storage-id"}, "mount_path": "/tmp/qid"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=StorageHttp())
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    with pytest.raises(NetdiskRapidError) as exc:
        await client.create_temporary_storage(detected)

    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED"
    assert "resource_id" in exc.value.message


async def test_openlist_create_temporary_storage_ignores_boolean_id_and_uses_resource_id() -> None:
    class StorageHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"id": True, "resource_id": "storage-id", "mount_path": "/tmp/qid"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=StorageHttp())
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    temporary = await client.create_temporary_storage(detected)

    assert temporary.resource_id == "storage-id"


async def test_openlist_create_temporary_storage_ignores_nonstring_id_and_uses_resource_id() -> None:
    class StorageHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"id": {"value": "dirty"}, "resource_id": "storage-id", "mount_path": "/tmp/qid"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=StorageHttp())
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    temporary = await client.create_temporary_storage(detected)

    assert temporary.resource_id == "storage-id"


async def test_openlist_create_temporary_storage_ignores_blank_id_and_uses_resource_id() -> None:
    class StorageHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"id": "  ", "resource_id": "storage-id", "mount_path": "/tmp/qid"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=StorageHttp())
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    temporary = await client.create_temporary_storage(detected)

    assert temporary.resource_id == "storage-id"


async def test_openlist_create_temporary_storage_treats_blank_id_as_missing() -> None:
    class StorageHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"id": "  ", "mount_path": "/tmp/qid"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=StorageHttp())
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    temporary = await client.create_temporary_storage(detected)

    expected_hash = hashlib.sha256(b"qid").hexdigest()[:24]
    assert temporary.resource_id == f"openlist-dynamic:quark_share:{expected_hash}"
    assert "qid" not in temporary.resource_id


async def test_openlist_create_temporary_storage_ignores_boolean_mount_path_and_uses_mount() -> None:
    class StorageHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"id": "storage-id", "mount_path": True, "mount": "/tmp/qid"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=StorageHttp())
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    temporary = await client.create_temporary_storage(detected)

    assert temporary.mount_path == "/tmp/qid"


async def test_openlist_create_temporary_storage_ignores_nonstring_mount_path_and_uses_mount() -> None:
    class StorageHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"id": "storage-id", "mount_path": ["dirty"], "mount": "/tmp/qid"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=StorageHttp())
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    temporary = await client.create_temporary_storage(detected)

    assert temporary.mount_path == "/tmp/qid"


async def test_openlist_create_temporary_storage_ignores_blank_mount_path_and_uses_mount() -> None:
    class StorageHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"id": "storage-id", "mount_path": "  ", "mount": "/tmp/qid"}})

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=StorageHttp())
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    temporary = await client.create_temporary_storage(detected)

    assert temporary.mount_path == "/tmp/qid"


async def test_openlist_create_temporary_storage_treats_blank_mount_path_as_missing() -> None:
    class StorageHttp(FakeHttp):
        def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            self.posts.append((url, json, headers))
            return FakeResponse({"code": 200, "data": {"id": "storage-id", "mount_path": "  "}})

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=StorageHttp())
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    temporary = await client.create_temporary_storage(detected)

    assert temporary.mount_path == "/netdisk-rapid/storage-id"


async def test_openlist_http_client_creates_and_deletes_dynamic_storage() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)
    detected = DetectedShare("quark_share", "qid", "pw", "https://pan.quark.cn/s/qid", "high")

    temporary = await client.create_temporary_storage(detected)
    await client.delete_temporary_storage(temporary)

    assert isinstance(temporary, TemporaryResourceRecord)
    assert temporary.mount_path == "/tmp/qid"
    assert http.posts[-1][0].endswith("/api/admin/storage/delete")


async def test_openlist_delete_temporary_storage_uses_upstream_file_id() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)
    temporary = TemporaryResourceRecord(
        resource_id="openlist-dynamic:quark_share:hash:quark:v1",
        resource_type="openlist_storage",
        provider="quark_share",
        mount_path="/tmp/qid",
        file_id="upstream-storage-id",
        source_identity="quark_share:hash",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        cleanup_status="pending",
    )

    await client.delete_temporary_storage(temporary)

    assert http.posts[-1][1] == {"id": "upstream-storage-id", "mount_path": "/tmp/qid"}


async def test_openlist_delete_temporary_storage_ignores_blank_upstream_file_id() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)
    temporary = TemporaryResourceRecord(
        resource_id="openlist-dynamic:quark_share:hash:quark:v1",
        resource_type="openlist_storage",
        provider="quark_share",
        mount_path="/tmp/qid",
        file_id="  ",
        source_identity="quark_share:hash",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        cleanup_status="pending",
    )

    await client.delete_temporary_storage(temporary)

    assert http.posts[-1][1] == {"id": "openlist-dynamic:quark_share:hash:quark:v1", "mount_path": "/tmp/qid"}


async def test_openlist_delete_temporary_storage_rejects_nonstring_resource_id_before_request() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)
    temporary = TemporaryResourceRecord(
        resource_id=True,
        resource_type="openlist_storage",
        provider="quark_share",
        mount_path="/tmp/qid",
        file_id=None,
        source_identity="quark_share:hash",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        cleanup_status="pending",
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await client.delete_temporary_storage(temporary)

    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED"
    assert "resource_id" in exc.value.message
    assert http.posts == []


async def test_openlist_delete_temporary_storage_omits_missing_mount_path() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)
    temporary = TemporaryResourceRecord(
        resource_id="openlist-dynamic:quark_share:hash:quark:v1",
        resource_type="openlist_storage",
        provider="quark_share",
        mount_path=None,
        file_id="upstream-storage-id",
        source_identity="quark_share:hash",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        cleanup_status="pending",
    )

    await client.delete_temporary_storage(temporary)

    assert http.posts[-1][1] == {"id": "upstream-storage-id"}


async def test_openlist_list_path_can_force_refresh() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)

    await client.list_path("/夸克网盘", refresh=True)

    assert http.posts[-1][1]["refresh"] is True
