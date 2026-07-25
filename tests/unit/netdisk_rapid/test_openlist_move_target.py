from __future__ import annotations

import importlib

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_client import OpenListStorageView

pytestmark = pytest.mark.asyncio


def target_module():
    try:
        return importlib.import_module("services.netdisk_rapid.openlist_move_target")
    except ModuleNotFoundError:
        pytest.fail("OpenList move target module is not implemented")


class FakeOpenListApi:
    def __init__(self, storages: list[OpenListStorageView], items: dict[str, dict[str, object]] | None = None) -> None:
        self.storages = tuple(storages)
        self.items = items or {}
        self.list_calls = 0
        self.get_calls: list[str] = []

    async def list_storages(self) -> tuple[OpenListStorageView, ...]:
        self.list_calls += 1
        return self.storages

    async def get_path_item(self, path: str) -> dict[str, object]:
        self.get_calls.append(path)
        if path not in self.items:
            raise NetdiskRapidError("OPENLIST_API_FAILED", "missing target")
        return self.items[path]


class FakeCidGateway:
    def __init__(self, paths: dict[str, str] | None = None) -> None:
        self.paths = paths or {}
        self.calls: list[str] = []

    async def get_directory_path(self, cid: str) -> str:
        self.calls.append(cid)
        return self.paths.get(cid, "/")


def resolver(
    *,
    storages: list[OpenListStorageView] | None = None,
    items: dict[str, dict[str, object]] | None = None,
    gateway: FakeCidGateway | None = None,
):
    api = FakeOpenListApi(
        storages or [OpenListStorageView(6, "115 Open", "/115网盘", "work")],
        items or {"/115网盘": {"name": "115网盘", "is_dir": True}},
    )
    gateway = gateway or FakeCidGateway()
    return target_module().OpenListMoveTargetResolver(openlist_api=api, cid_gateway=gateway), api, gateway


async def test_root_cid_maps_to_the_only_working_115_open_mount() -> None:
    target, api, gateway = resolver()

    result = await target.resolve("0")

    assert result == "/115网盘"
    assert gateway.calls == ["0"]
    assert api.get_calls == ["/115网盘"]


async def test_custom_cid_is_resolved_and_verified_inside_mount() -> None:
    target, api, gateway = resolver(
        gateway=FakeCidGateway({"99": "/秒传/电影"}),
        items={"/115网盘/秒传/电影": {"name": "电影", "is_dir": True}},
    )

    result = await target.resolve("99")

    assert result == "/115网盘/秒传/电影"
    assert gateway.calls == ["99"]
    assert api.get_calls == ["/115网盘/秒传/电影"]


async def test_multiple_115_mounts_fail_instead_of_guessing() -> None:
    target, _api, gateway = resolver(
        storages=[
            OpenListStorageView(6, "115 Open", "/115-A", "work"),
            OpenListStorageView(7, "115 Open", "/115-B", "work"),
        ]
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await target.resolve("0")

    assert exc.value.code == "OPENLIST_MOVE_TARGET_AMBIGUOUS"
    assert gateway.calls == []


async def test_disabled_or_missing_115_mount_is_not_selected() -> None:
    target, _api, gateway = resolver(
        storages=[
            OpenListStorageView(6, "115 Open", "/115-disabled", "disabled"),
            OpenListStorageView(7, "Quark", "/夸克", "work"),
        ]
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await target.resolve("0")

    assert exc.value.code == "OPENLIST_MOVE_TARGET_NOT_CONFIGURED"
    assert gateway.calls == []


@pytest.mark.parametrize("cid", ["", " ", "abc", "-1", True, None])
async def test_invalid_cid_is_rejected_before_discovery(cid: object) -> None:
    target, api, gateway = resolver()

    with pytest.raises(NetdiskRapidError) as exc:
        await target.resolve(cid)

    assert exc.value.code == "OPENLIST_MOVE_TARGET_INVALID"
    assert api.list_calls == 0
    assert gateway.calls == []


async def test_missing_or_non_directory_destination_does_not_fall_back_to_root() -> None:
    target, api, _gateway = resolver(gateway=FakeCidGateway({"99": "/不存在"}), items={"/115网盘": {"is_dir": True}})

    with pytest.raises(NetdiskRapidError) as exc:
        await target.resolve("99")

    assert exc.value.code == "OPENLIST_MOVE_TARGET_INVALID"
    assert api.get_calls == ["/115网盘/不存在"]


async def test_gateway_path_traversal_is_rejected() -> None:
    target, api, _gateway = resolver(gateway=FakeCidGateway({"99": "/秒传/../根目录"}))

    with pytest.raises(NetdiskRapidError) as exc:
        await target.resolve("99")

    assert exc.value.code == "OPENLIST_MOVE_TARGET_INVALID"
    assert api.get_calls == []


async def test_pan115_gateway_uses_directory_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[object, str, dict[str, object]]] = []

    async def fake_get_path(client, cid, **kwargs):
        calls.append((client, cid, kwargs))
        return "/秒传/电影"

    import p115client.tool.attr

    monkeypatch.setattr(p115client.tool.attr, "get_path", fake_get_path)
    sdk = object()
    gateway = target_module().Pan115CidPathGateway(sdk)

    result = await gateway.get_directory_path("99")

    assert result == "/秒传/电影"
    assert calls == [
        (
            sdk,
            "99",
            {"ensure_file": False, "refresh": True, "escape": False, "async_": True},
        )
    ]


async def test_pan115_gateway_builds_sdk_lazily_only_for_custom_cid(monkeypatch: pytest.MonkeyPatch) -> None:
    sdk = object()
    factory_calls = 0
    get_path_clients: list[object] = []

    def sdk_factory() -> object:
        nonlocal factory_calls
        factory_calls += 1
        return sdk

    async def fake_get_path(client, cid, **kwargs):
        get_path_clients.append(client)
        return "/秒传"

    import p115client.tool.attr

    monkeypatch.setattr(p115client.tool.attr, "get_path", fake_get_path)
    gateway = target_module().Pan115CidPathGateway(sdk_client_factory=sdk_factory)

    assert await gateway.get_directory_path("0") == "/"
    assert factory_calls == 0
    assert await gateway.get_directory_path("99") == "/秒传"
    assert await gateway.get_directory_path("100") == "/秒传"
    assert factory_calls == 1
    assert get_path_clients == [sdk, sdk]


async def test_pan115_gateway_sanitizes_sdk_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def failing_get_path(client, cid, **kwargs):
        raise OSError("UID=secret https://115.example/path")

    import p115client.tool.attr

    monkeypatch.setattr(p115client.tool.attr, "get_path", failing_get_path)
    gateway = target_module().Pan115CidPathGateway(object())

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.get_directory_path("99")

    assert exc.value.code == "OPENLIST_MOVE_TARGET_INVALID"
    assert "UID=secret" not in exc.value.message
    assert "115.example" not in exc.value.message
