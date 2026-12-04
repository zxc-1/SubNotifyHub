from __future__ import annotations

import importlib
from typing import Any

import pytest


def _make_cd2_client():
    from integrations import cd2_client

    client = cd2_client.Cd2Client.__new__(cd2_client.Cd2Client)
    client.cfg = cd2_client.Cd2Config(
        mode="cloudapi",
        base_url="http://127.0.0.1:19798",
        username="demo",
        password="secret",
    )
    client._client = None
    return client


def _make_cloud115_client():
    from integrations.cloud115.client import Cloud115Client

    client = Cloud115Client.__new__(Cloud115Client)
    client.cookie_str = "UID=1;CID=2;SEID=3"
    client.timeout = 30.0
    client._sdk = object()
    client._logged_files_paging = False
    return client


def test_pr14_exact_name_modules_exist() -> None:
    cd2_transport = importlib.import_module("integrations.cd2_transport")
    cd2_offline_flow = importlib.import_module("integrations.cd2_offline_flow")
    cd2_task_flow = importlib.import_module("integrations.cd2_task_flow")
    cloud115_transport = importlib.import_module("integrations.cloud115_transport")
    cloud115_fs_flow = importlib.import_module("integrations.cloud115_fs_flow")
    cloud115_file_ops = importlib.import_module("integrations.cloud115_file_ops")

    assert callable(getattr(cd2_transport, "connect_client", None))
    assert callable(getattr(cd2_transport, "call_rpc", None))
    assert callable(getattr(cd2_offline_flow, "add_offline", None))
    assert callable(getattr(cd2_task_flow, "get_download_task", None))
    assert callable(getattr(cloud115_transport, "await_with_timeout", None))
    assert callable(getattr(cloud115_fs_flow, "get_downpath", None))
    assert callable(getattr(cloud115_fs_flow, "fs_list_folders", None))
    assert callable(getattr(cloud115_file_ops, "move_files", None))
    assert callable(getattr(cloud115_file_ops, "delete_files", None))


def test_cd2_client_transport_wrappers_delegate(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations import cd2_transport

    client = _make_cd2_client()
    marker = object()
    seen: dict[str, Any] = {}

    def _fake_connect(instance: Any) -> object:
        seen["connect"] = instance
        instance._client = marker
        return marker

    monkeypatch.setattr(cd2_transport, "connect_client", _fake_connect)

    client._connect()

    assert seen["connect"] is client
    assert client._client is marker


@pytest.mark.asyncio
async def test_cd2_client_call_rpc_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations import cd2_transport

    client = _make_cd2_client()
    seen: dict[str, Any] = {}
    marker = {"ok": True}

    async def _fake_call_rpc(instance: Any, rpc_name: str, req: Any | None) -> dict[str, Any]:
        seen["args"] = (instance, rpc_name, req)
        return marker

    monkeypatch.setattr(cd2_transport, "call_rpc", _fake_call_rpc)

    result = await client._call_rpc("ListTasks", {"page": 1})

    assert result is marker
    assert seen["args"] == (client, "ListTasks", {"page": 1})


@pytest.mark.asyncio
async def test_cd2_client_aclose_closes_grpc_channel_once() -> None:
    client = _make_cd2_client()
    calls: list[str] = []

    class _Channel:
        def close(self) -> None:
            calls.append("close")

    client._grpc_channel = _Channel()
    client._client = object()

    await client.aclose()
    await client.aclose()

    assert calls == ["close"]
    assert client._client is None
    assert client._grpc_channel is None


def test_cloud115_client_supports_legacy_p115client_constructor(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations.cloud115 import client as cloud115_client

    seen: dict[str, Any] = {}
    warnings: list[str] = []

    class LegacyP115Client:
        def __init__(self, cookies: str) -> None:
            seen["cookies"] = cookies

    monkeypatch.setattr(cloud115_client, "P115Client", LegacyP115Client)
    monkeypatch.setattr(cloud115_client.logger, "warn_once", lambda message, **_kwargs: warnings.append(str(message)))

    client = cloud115_client.Cloud115Client(" UID=1; CID=2; SEID=3 ")

    assert seen == {"cookies": "UID=1;CID=2;SEID=3"}
    assert isinstance(client._sdk, LegacyP115Client)
    assert warnings == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("module_name", "func_name", "method_name", "args", "kwargs"),
    [
        ("cd2_offline_flow", "add_offline", "add_offline", ("magnet:?xt=urn:btih:abc", "/downloads", "demo"), {}),
        ("cd2_task_flow", "get_download_task", "get_download_task", ("task-1",), {"save_path": "/dl"}),
    ],
)
async def test_cd2_client_public_wrappers_delegate(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    func_name: str,
    method_name: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> None:
    client = _make_cd2_client()
    target_module = importlib.import_module(f"integrations.{module_name}")
    seen: dict[str, Any] = {}
    marker = object()

    async def _fake_impl(*call_args: Any, **call_kwargs: Any) -> object:
        seen["args"] = call_args
        seen["kwargs"] = call_kwargs
        return marker

    monkeypatch.setattr(target_module, func_name, _fake_impl)

    result = await getattr(client, method_name)(*args, **kwargs)

    assert result is marker
    assert seen["args"][0] is client
    assert seen["args"][1:] == args
    assert seen["kwargs"] == kwargs


@pytest.mark.asyncio
async def test_cloud115_client_transport_wrapper_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations import cloud115_transport

    client = _make_cloud115_client()
    seen: dict[str, Any] = {}
    marker = object()

    async def _fake_await(instance: Any, coro: Any, *, action: str) -> object:
        seen["args"] = (instance, coro)
        seen["action"] = action
        return marker

    monkeypatch.setattr(cloud115_transport, "await_with_timeout", _fake_await)

    coro = object()
    result = await client._await_with_timeout(coro, action="demo")

    assert result is marker
    assert seen["args"] == (client, coro)
    assert seen["action"] == "demo"


@pytest.mark.asyncio
async def test_cloud115_transport_downpath_calls_modern_sdk_without_positional_base_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from integrations import cloud115_transport
    from integrations.cloud115 import client as cloud115_client

    client = _make_cloud115_client()
    marker = {"state": True, "data": []}
    seen: dict[str, Any] = {}

    class ModernSdk:
        def offline_download_path(self, **kwargs: Any) -> dict[str, Any]:
            seen["kwargs"] = kwargs
            return marker

    async def _fake_await(coro: Any, *, action: str) -> object:
        seen["await"] = action
        return coro

    monkeypatch.setattr(cloud115_client, "check_response", lambda resp: resp)
    client._sdk = ModernSdk()
    client._await_with_timeout = _fake_await  # type: ignore[method-assign]

    result = await cloud115_transport.offline_download_path(client)

    assert result is marker
    assert seen["kwargs"] == {"async_": True}
    assert seen["await"] == "downpath"


@pytest.mark.asyncio
async def test_cloud115_transport_downpath_supports_legacy_clouddownload_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from integrations import cloud115_transport
    from integrations.cloud115 import client as cloud115_client

    client = _make_cloud115_client()
    marker = {"state": True, "data": []}
    seen: dict[str, Any] = {}

    class LegacySdk:
        def clouddownload_downpath(self, **kwargs: Any) -> dict[str, Any]:
            seen["kwargs"] = kwargs
            return marker

    async def _fake_await(coro: Any, *, action: str) -> object:
        seen["await"] = action
        return coro

    monkeypatch.setattr(cloud115_client, "check_response", lambda resp: resp)
    client._sdk = LegacySdk()
    client._await_with_timeout = _fake_await  # type: ignore[method-assign]

    result = await cloud115_transport.offline_download_path(client)

    assert result is marker
    assert seen["kwargs"] == {"async_": True}
    assert seen["await"] == "downpath"


@pytest.mark.asyncio
async def test_cloud115_transport_offline_list_supports_legacy_clouddownload_task_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from integrations import cloud115_transport
    from integrations.cloud115 import client as cloud115_client

    client = _make_cloud115_client()
    marker = {"state": True, "tasks": []}
    seen: dict[str, Any] = {}

    class LegacySdk:
        def clouddownload_task_list(self, page: int, **kwargs: Any) -> dict[str, Any]:
            seen["page"] = page
            seen["kwargs"] = kwargs
            return marker

    async def _fake_await(coro: Any, *, action: str) -> object:
        seen["await"] = action
        return coro

    monkeypatch.setattr(cloud115_client, "check_response", lambda resp: resp)
    client._sdk = LegacySdk()
    client._await_with_timeout = _fake_await  # type: ignore[method-assign]

    result = await cloud115_transport.offline_list(client, 2)

    assert result is marker
    assert seen["page"] == 2
    assert seen["kwargs"] == {"async_": True}
    assert seen["await"] == "task_list"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("module_name", "func_name", "method_name", "args", "kwargs"),
    [
        ("cloud115_fs_flow", "get_downpath", "get_downpath", (), {"force_refresh": True}),
        ("cloud115_fs_flow", "list_downpath", "list_downpath", (), {"selected_file_id": 9, "force_refresh": True}),
        ("cloud115_fs_flow", "fs_list_folders", "fs_list_folders", (), {"cid": 12, "offset": 3, "limit": 7}),
        ("cloud115_fs_flow", "list_child_folders", "list_child_folders", (), {"cid": 4, "offset": 1, "limit": 8}),
        ("cloud115_file_ops", "move_files", "move_files", ([1, 2], 99), {}),
        ("cloud115_file_ops", "delete_files", "delete_files", ([1, 2],), {"to_recycle": False}),
        ("cloud115_file_ops", "move_file", "move_file", (88, 99), {}),
        ("cloud115_file_ops", "delete_file", "delete_file", (88,), {"to_recycle": False}),
    ],
)
async def test_cloud115_client_public_wrappers_delegate(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    func_name: str,
    method_name: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> None:
    client = _make_cloud115_client()
    target_module = importlib.import_module(f"integrations.{module_name}")
    seen: dict[str, Any] = {}
    marker = object()

    async def _fake_impl(*call_args: Any, **call_kwargs: Any) -> object:
        seen["args"] = call_args
        seen["kwargs"] = call_kwargs
        return marker

    monkeypatch.setattr(target_module, func_name, _fake_impl)

    result = await getattr(client, method_name)(*args, **kwargs)

    assert result is marker
    assert seen["args"][0] is client
    assert seen["args"][1:] == args
    assert seen["kwargs"] == kwargs
