from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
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


class StockAdminHttp:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = responses
        self.requests: list[tuple[str, str, dict[str, object]]] = []

    def get(self, url: str, **kwargs: object) -> FakeResponse:
        self.requests.append(("GET", url, kwargs))
        return self.responses.pop(0)

    def post(self, url: str, **kwargs: object) -> FakeResponse:
        self.requests.append(("POST", url, kwargs))
        return self.responses.pop(0)


async def test_openlist_file_api_maps_and_redacts_network_failure() -> None:
    class NetworkFailureHttp:
        async def post(self, url: str, **kwargs: object):
            request = httpx.Request("POST", url)
            raise httpx.ConnectError(
                "offline token=openlist-token https://upstream.invalid",
                request=request,
            )

    client = OpenListHttpApiClient(
        base_url="https://openlist.example",
        token="openlist-token",
        http_client=NetworkFailureHttp(),
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_path_item("/a.bin")

    assert exc.value.code == "OPENLIST_API_FAILED"
    assert "openlist-token" not in exc.value.message
    assert "upstream.invalid" not in exc.value.message


async def test_stock_admin_lists_registered_driver_names() -> None:
    http = StockAdminHttp([FakeResponse({"code": 200, "data": ["123PanShare", "PikPakShare"]})])
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)

    result = await client.list_driver_names()

    assert result == ("123PanShare", "PikPakShare")
    assert http.requests == [("GET", "https://openlist.example/api/admin/driver/names", {"headers": {"Authorization": "token"}})]


async def test_stock_admin_creates_storage_with_exact_openlist_contract() -> None:
    addition = '{"sharekey":"share-secret","sharepassword":"password-secret","root_folder_id":"0","accesstoken":""}'
    http = StockAdminHttp([FakeResponse({"code": 200, "data": {"id": 17}})])
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)

    storage_id = await client.create_storage(
        mount_path="/SubNotifyHub-Rapid-123-deadbeef",
        driver="123PanShare",
        addition=addition,
        remark="SubNotifyHub Rapid temporary source",
        web_proxy=True,
    )

    assert storage_id == 17
    assert http.requests[0] == (
        "POST",
        "https://openlist.example/api/admin/storage/create",
        {
            "json": {
                "mount_path": "/SubNotifyHub-Rapid-123-deadbeef",
                "driver": "123PanShare",
                "addition": addition,
                "remark": "SubNotifyHub Rapid temporary source",
                "web_proxy": True,
            },
            "headers": {"Authorization": "token"},
        },
    )


async def test_stock_admin_create_rolls_back_failed_initialized_storage_without_leaking_addition() -> None:
    sentinel = "share-secret:password-secret"
    http = StockAdminHttp(
        [
            FakeResponse({"code": 500, "message": sentinel, "data": {"id": 17}}),
            FakeResponse({"code": 200, "data": {}}),
        ]
    )
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.create_storage(mount_path="/tmp", driver="123PanShare", addition=sentinel, remark="temporary")

    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED"
    assert sentinel not in exc.value.message
    assert http.requests[1] == (
        "POST",
        "https://openlist.example/api/admin/storage/delete",
        {"params": {"id": "17"}, "headers": {"Authorization": "token"}},
    )


async def test_stock_admin_deletes_storage_with_numeric_query_parameter() -> None:
    http = StockAdminHttp([FakeResponse({"code": 200, "data": {}})])
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)

    await client.delete_storage(17)

    assert http.requests == [
        (
            "POST",
            "https://openlist.example/api/admin/storage/delete",
            {"params": {"id": "17"}, "headers": {"Authorization": "token"}},
        )
    ]


async def test_stock_admin_create_reports_failed_rollback_instead_of_hiding_residual_storage() -> None:
    http = StockAdminHttp(
        [
            FakeResponse({"code": 500, "data": {"id": 17}}),
            FakeResponse({"code": 500, "data": {}}),
        ]
    )
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.create_storage(mount_path="/tmp", driver="123PanShare", addition="{}", remark="temporary")

    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CLEANUP_FAILED"


async def test_create_storage_preserves_structured_provider_not_configured() -> None:
    client = OpenListHttpApiClient(
        base_url="https://openlist.example", token="token", http_client=CreateFailureHttp("OPENLIST_PROVIDER_NOT_CONFIGURED", "driver is not configured")
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await client.create_storage(mount_path="/tmp", driver="123PanShare", addition="{}", remark="temporary")

    assert exc.value.code == "OPENLIST_PROVIDER_NOT_CONFIGURED"


async def test_create_storage_maps_unknown_machine_code_to_create_failed() -> None:
    client = OpenListHttpApiClient(
        base_url="https://openlist.example", token="token", http_client=CreateFailureHttp("UPSTREAM_CREATE_REJECTED", "create rejected")
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await client.create_storage(mount_path="/tmp", driver="123PanShare", addition="{}", remark="temporary")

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


async def test_openlist_list_path_can_force_refresh() -> None:
    http = FakeHttp()
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)

    await client.list_path("/夸克网盘", refresh=True)

    assert http.posts[-1][1]["refresh"] is True
