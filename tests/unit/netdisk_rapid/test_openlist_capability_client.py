from __future__ import annotations

import httpx
import pytest

from services.netdisk_rapid import openlist_client as openlist_client_module
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_client import OpenListHttpApiClient

pytestmark = pytest.mark.asyncio


class CapabilityResponse:
    def __init__(self, payload: object, status_code: int = 200, *, content_type: str | None = None) -> None:
        self._payload = payload
        self.status_code = status_code
        self.headers = {"content-type": content_type} if content_type else {}

    def json(self) -> object:
        return self._payload

    def raise_for_status(self) -> None:
        return None


class CapabilityHttp:
    def __init__(self, *, payload: object, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code
        self.gets: list[tuple[str, dict[str, str]]] = []

    async def get(self, url: str, headers: dict[str, str]) -> CapabilityResponse:
        self.gets.append((url, headers))
        return CapabilityResponse(self.payload, self.status_code)


def capability_client(*, providers: list[dict[str, object]]) -> OpenListHttpApiClient:
    http = CapabilityHttp(payload={"code": 200, "data": {"version": 1, "providers": providers}})
    return OpenListHttpApiClient(base_url="https://openlist.example", token="secret-token", http_client=http)


async def test_get_storage_capabilities_parses_discovered_providers() -> None:
    http = CapabilityHttp(
        status_code=200,
        payload={
            "code": 200,
            "data": {
                "version": 1,
                "providers": [
                    {"provider": "quark_share", "configured": True, "temporary_storage": True, "message": None},
                    {"provider": "uc_share", "configured": False, "temporary_storage": True, "message": "driver is not configured"},
                ],
            },
        },
    )
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="secret-token", http_client=http)

    result = await client.get_storage_capabilities()

    assert result.mode == "discovered"
    assert result.for_provider("quark_share").ready is True
    assert result.for_provider("uc_share").configured is False
    assert http.gets == [("https://openlist.example/api/admin/storage/capabilities", {"Authorization": "secret-token"})]


@pytest.mark.parametrize("status_code", [404, 405])
async def test_get_storage_capabilities_uses_legacy_mode_only_for_missing_endpoint(status_code: int) -> None:
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=CapabilityHttp(status_code=status_code, payload={}))

    result = await client.get_storage_capabilities()

    assert result.mode == "legacy_create_probe"
    assert result.providers == ()


async def test_get_storage_capabilities_treats_openlist_spa_html_as_legacy_endpoint() -> None:
    class SpaFallbackHttp(CapabilityHttp):
        async def get(self, url: str, headers: dict[str, str]) -> CapabilityResponse:
            self.gets.append((url, headers))
            return CapabilityResponse({}, 200, content_type="text/html; charset=utf-8")

    client = OpenListHttpApiClient(
        base_url="https://openlist.example",
        token="token",
        http_client=SpaFallbackHttp(payload={}),
    )

    result = await client.get_storage_capabilities()

    assert result.mode == "legacy_create_probe"
    assert result.providers == ()


@pytest.mark.parametrize(
    ("status_code", "error_code"),
    [(401, "OPENLIST_AUTH_FAILED"), (403, "OPENLIST_AUTH_FAILED"), (500, "OPENLIST_CAPABILITY_CHECK_FAILED")],
)
async def test_get_storage_capabilities_maps_http_failures(status_code: int, error_code: str) -> None:
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=CapabilityHttp(status_code=status_code, payload={}))

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_storage_capabilities()

    assert exc.value.code == error_code


async def test_get_storage_capabilities_drops_dirty_and_unknown_entries() -> None:
    client = capability_client(
        providers=[
            {"provider": "quark_share", "configured": "true", "temporary_storage": True},
            {"provider": "forged_provider", "configured": True, "temporary_storage": True},
            {"provider": "uc_share", "configured": False, "temporary_storage": True},
        ]
    )

    result = await client.get_storage_capabilities()

    assert [item.provider for item in result.providers] == ["uc_share"]


@pytest.mark.parametrize(
    "data",
    [None, [], {"version": True, "providers": []}, {"version": 1.0, "providers": []}, {"version": "1", "providers": []}, {"version": 1, "providers": {}}],
)
async def test_get_storage_capabilities_rejects_malformed_contract(data: object) -> None:
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=CapabilityHttp(payload={"code": 200, "data": data}))

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_storage_capabilities()

    assert exc.value.code == "OPENLIST_CAPABILITY_CHECK_FAILED"


async def test_get_storage_capabilities_maps_json_decode_failure() -> None:
    class InvalidJsonResponse(CapabilityResponse):
        def json(self) -> object:
            raise ValueError("token=secret https://upstream.invalid")

    class InvalidJsonHttp(CapabilityHttp):
        async def get(self, url: str, headers: dict[str, str]) -> InvalidJsonResponse:
            self.gets.append((url, headers))
            return InvalidJsonResponse({}, 200)

    client = OpenListHttpApiClient(
        base_url="https://openlist.example",
        token="secret-token",
        http_client=InvalidJsonHttp(payload={}),
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_storage_capabilities()

    assert exc.value.code == "OPENLIST_CAPABILITY_CHECK_FAILED"
    assert "secret" not in exc.value.message
    assert "upstream.invalid" not in exc.value.message


async def test_get_storage_capabilities_redacts_provider_message() -> None:
    message = "token=secret-token https://upstream.invalid"
    client = capability_client(providers=[{"provider": "quark_share", "configured": False, "temporary_storage": True, "message": message}])

    result = await client.get_storage_capabilities()

    message = result.providers[0].message or ""
    assert all(item not in message for item in ("secret-token", "upstream.invalid"))


@pytest.mark.parametrize(("base_url", "token"), [("", "token"), ("https://openlist.example", "")])
async def test_get_storage_capabilities_requires_transport(base_url: str, token: str) -> None:
    http = CapabilityHttp(payload={})
    client = OpenListHttpApiClient(base_url=base_url, token=token, http_client=http)

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_storage_capabilities()

    assert exc.value.code == "SOURCE_TRANSPORT_NOT_CONFIGURED"
    assert http.gets == []


async def test_get_storage_capabilities_logs_only_unknown_provider_code(monkeypatch: pytest.MonkeyPatch) -> None:
    class Recorder:
        calls: list[tuple[object, tuple[object, ...], dict[str, object]]] = []

        def warn(self, message: object, *args: object, **kwargs: object) -> None:
            self.calls.append((message, args, kwargs))

    recorder = Recorder()
    monkeypatch.setattr(openlist_client_module, "biz", recorder, raising=False)
    dirty_message = "token=secret-token password=pw raw_url=https://pan.quark.cn/s/qid"
    full_payload = {"provider": "forged_provider", "configured": True, "temporary_storage": True, "message": dirty_message}
    client = capability_client(providers=[full_payload])

    result = await client.get_storage_capabilities()

    assert result.providers == ()
    assert recorder.calls
    logged = repr(recorder.calls)
    assert "forged_provider" in logged
    assert recorder.calls[0][2] == {"provider": "forged_provider"}
    for forbidden in ("token", "password", "raw_url", "secret-token", "pan.quark.cn", repr(full_payload)):
        assert forbidden not in logged


async def test_get_storage_capabilities_maps_network_failure() -> None:
    class NetworkFailureHttp:
        async def get(self, url: str, headers: dict[str, str]):
            request = httpx.Request("GET", url, headers=headers)
            raise httpx.ConnectError("offline", request=request)

    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=NetworkFailureHttp())

    with pytest.raises(NetdiskRapidError) as exc:
        await client.get_storage_capabilities()

    assert exc.value.code == "OPENLIST_CAPABILITY_CHECK_FAILED"


class StorageRouteHttp:
    def __init__(self, routes: dict[str, object]) -> None:
        self.routes = routes
        self.gets: list[tuple[str, dict[str, str]]] = []

    async def get(self, url: str, headers: dict[str, str]) -> CapabilityResponse:
        self.gets.append((url, headers))
        path = url.removeprefix("https://openlist.example")
        return CapabilityResponse(self.routes[path])


async def test_list_storages_parses_stock_openlist_contract() -> None:
    http = StorageRouteHttp(
        {
            "/api/admin/storage/list": {
                "code": 200,
                "data": {
                    "content": [
                        {"id": 2, "driver": "Quark", "mount_path": "/夸克网盘", "status": "work"},
                        {"id": 3, "driver": "BaiduNetdisk", "mount_path": "/百度网盘", "status": "work"},
                    ]
                },
            }
        }
    )
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)

    result = await client.list_storages()

    assert [(item.id, item.driver, item.mount_path, item.status) for item in result] == [
        (2, "Quark", "/夸克网盘", "work"),
        (3, "BaiduNetdisk", "/百度网盘", "work"),
    ]


async def test_get_storage_returns_stock_openlist_detail_without_logging_addition() -> None:
    addition = '{"cookie":"cookie-secret","root_folder_id":"0"}'
    http = StorageRouteHttp(
        {
            "/api/admin/storage/get?id=2": {
                "code": 200,
                "data": {"id": 2, "driver": "Quark", "mount_path": "/夸克网盘", "status": "work", "addition": addition},
            }
        }
    )
    client = OpenListHttpApiClient(base_url="https://openlist.example", token="token", http_client=http)

    result = await client.get_storage(2)

    assert result["addition"] == addition
    assert http.gets == [("https://openlist.example/api/admin/storage/get?id=2", {"Authorization": "token"})]


@pytest.mark.parametrize(
    "item",
    [
        {"id": True, "driver": "Quark", "mount_path": "/q", "status": "work"},
        {"id": 2, "driver": "", "mount_path": "/q", "status": "work"},
        {"id": 2, "driver": "Quark", "mount_path": "", "status": "work"},
        {"id": 2, "driver": "Quark", "mount_path": "/q", "status": 1},
    ],
)
async def test_list_storages_rejects_dirty_items(item: dict[str, object]) -> None:
    client = OpenListHttpApiClient(
        base_url="https://openlist.example",
        token="token",
        http_client=StorageRouteHttp({"/api/admin/storage/list": {"code": 200, "data": {"content": [item]}}}),
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await client.list_storages()

    assert exc.value.code == "OPENLIST_STORAGE_CONTRACT_INVALID"
