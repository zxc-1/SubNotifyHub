from __future__ import annotations

import asyncio
import importlib
import sys
from types import ModuleType

import pytest


@pytest.fixture(autouse=True)
def _reset_factory_clients() -> None:
    bootstrap = importlib.import_module("services.dedup.bootstrap")
    bootstrap.reset_clients()
    yield
    bootstrap.reset_clients()


def _install_cloud115_client_module(monkeypatch: pytest.MonkeyPatch):
    client_module = ModuleType("integrations.cloud115.client")

    class FakeCloud115Client:
        instances: list["FakeCloud115Client"] = []

        def __init__(self, cookie: str):
            self.cookie = cookie
            self.instance_id = len(self.instances) + 1
            self.__class__.instances.append(self)

    client_module.Cloud115Client = FakeCloud115Client
    monkeypatch.setitem(sys.modules, "integrations.cloud115.client", client_module)
    return FakeCloud115Client


def _install_cloud115_ops_module(monkeypatch: pytest.MonkeyPatch):
    ops_module = ModuleType("services.dedup.integrations.cloud115_ops")

    class FakeBatchConfig:
        pass

    class FakeCloud115FileOps:
        instances: list["FakeCloud115FileOps"] = []

        def __init__(self, client, config):
            self.client = client
            self.config = config
            self.instance_id = len(self.instances) + 1
            self.__class__.instances.append(self)

    ops_module.BatchConfig = FakeBatchConfig
    ops_module.Cloud115FileOps = FakeCloud115FileOps
    monkeypatch.setitem(sys.modules, "services.dedup.integrations.cloud115_ops", ops_module)
    return FakeBatchConfig, FakeCloud115FileOps


class _FakeConfigProvider:
    def __init__(self, cookie: str | None = None, emby: tuple[str | None, str | None] = ("", "")) -> None:
        self._cookie = cookie
        self._emby = emby

    def get_cloud115_cookie(self) -> str | None:
        return self._cookie

    def get_emby_config(self) -> tuple[str | None, str | None]:
        return self._emby


def test_reset_clients_clears_public_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    bootstrap = importlib.import_module("services.dedup.bootstrap")
    registry = bootstrap.get_client_registry()

    monkeypatch.setattr(registry, "_cloud115_client", object())
    monkeypatch.setattr(registry, "_cloud115_ops", object())
    monkeypatch.setattr(registry, "_emby_ops", object())

    bootstrap.reset_clients()

    assert registry._cloud115_client is None
    assert registry._cloud115_ops is None
    assert registry._emby_ops is None


def test_reset_clients_closes_emby_owned_fallback_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    bootstrap = importlib.import_module("services.dedup.bootstrap")
    registry = bootstrap.get_client_registry()
    core_http = importlib.import_module("core.http")

    class FakeAsyncClient:
        instances: list["FakeAsyncClient"] = []

        def __init__(self, *args, **kwargs) -> None:
            self.args = args
            self.kwargs = kwargs
            self.closed = False
            self.aclose_calls = 0
            self.__class__.instances.append(self)

        async def aclose(self) -> None:
            self.aclose_calls += 1
            self.closed = True

    async def _raise_get_http_client():
        raise RuntimeError("shared client unavailable")

    fake_httpx = ModuleType("httpx")
    fake_httpx.AsyncClient = FakeAsyncClient

    monkeypatch.setattr(registry, "_config_provider", _FakeConfigProvider(emby=("http://emby.local", "api-key")))
    monkeypatch.setattr(core_http, "get_http_client", _raise_get_http_client, raising=False)
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)

    emby_ops = bootstrap.get_emby_ops()

    assert emby_ops is not None
    fallback_http_client = asyncio.run(emby_ops._get_http_client())

    assert registry._emby_ops is emby_ops
    assert fallback_http_client is FakeAsyncClient.instances[0]
    assert fallback_http_client.closed is False

    bootstrap.reset_clients()

    assert fallback_http_client.closed is True
    assert fallback_http_client.aclose_calls == 1
    assert registry._emby_ops is None


def test_reset_clients_invalidates_batch_ops_cached_cleaner(monkeypatch: pytest.MonkeyPatch) -> None:
    bootstrap = importlib.import_module("services.dedup.bootstrap")
    batch_ops_module = importlib.import_module("services.dedup.services.batch_ops")
    cleaner_module = importlib.import_module("services.dedup.services.cleaner")

    first_cleaner = object()
    second_cleaner = object()
    cleaners = iter([first_cleaner, second_cleaner])
    monkeypatch.setattr(cleaner_module, "get_cleaner", lambda: next(cleaners))

    service = batch_ops_module.get_batch_ops_service()
    assert service.cleaner is first_cleaner

    bootstrap.reset_clients()

    refreshed = batch_ops_module.get_batch_ops_service()
    assert refreshed is not service
    assert refreshed.cleaner is second_cleaner


def test_force_new_lifecycle_rebuilds_public_registry_only(monkeypatch: pytest.MonkeyPatch) -> None:
    bootstrap = importlib.import_module("services.dedup.bootstrap")
    registry = bootstrap.get_client_registry()
    fake_client_cls = _install_cloud115_client_module(monkeypatch)
    monkeypatch.setattr(registry, "_config_provider", _FakeConfigProvider(cookie="cookie-demo"))

    first = bootstrap.get_cloud115_client()
    cached = bootstrap.get_cloud115_client()
    rebuilt = bootstrap.get_cloud115_client(force_new=True)
    public_registry = bootstrap.get_client_registry()

    assert first is cached
    assert rebuilt is not None
    assert rebuilt is not first
    assert fake_client_cls.instances == [first, rebuilt]
    assert [client.cookie for client in fake_client_cls.instances] == ["cookie-demo", "cookie-demo"]
    assert registry._cloud115_client is rebuilt
    assert public_registry is registry


def test_force_new_rebuilds_cloud115_file_ops_with_new_client(monkeypatch: pytest.MonkeyPatch) -> None:
    bootstrap = importlib.import_module("services.dedup.bootstrap")
    registry = bootstrap.get_client_registry()
    fake_client_cls = _install_cloud115_client_module(monkeypatch)
    fake_batch_cls, fake_ops_cls = _install_cloud115_ops_module(monkeypatch)
    monkeypatch.setattr(registry, "_config_provider", _FakeConfigProvider(cookie="cookie-demo"))

    first = bootstrap.get_cloud115_file_ops()
    cached = bootstrap.get_cloud115_file_ops()
    rebuilt = bootstrap.get_cloud115_file_ops(force_new=True)

    assert first is cached
    assert rebuilt is not None
    assert rebuilt is not first
    assert fake_ops_cls.instances == [first, rebuilt]
    assert isinstance(first.config, fake_batch_cls)
    assert isinstance(rebuilt.config, fake_batch_cls)
    assert first.client._client is fake_client_cls.instances[0]
    assert rebuilt.client._client is fake_client_cls.instances[1]
    assert registry._cloud115_client is fake_client_cls.instances[1]
    assert registry._cloud115_ops is rebuilt


def test_force_new_rebuilds_emby_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    bootstrap = importlib.import_module("services.dedup.bootstrap")
    registry = bootstrap.get_client_registry()
    client_registry_module = importlib.import_module("services.dedup.client_registry")

    class FakeEmbyGateway:
        instances: list["FakeEmbyGateway"] = []

        def __init__(self, base_url: str, api_key: str):
            self.base_url = base_url
            self.api_key = api_key
            self.instance_id = len(self.instances) + 1
            self.__class__.instances.append(self)

    monkeypatch.setattr(registry, "_config_provider", _FakeConfigProvider(emby=("http://emby.local", "api-key")))
    monkeypatch.setattr(client_registry_module.emby_gateway, "build_emby_gateway", FakeEmbyGateway)

    first = bootstrap.get_emby_ops()
    cached = bootstrap.get_emby_ops()
    rebuilt = bootstrap.get_emby_ops(force_new=True)

    assert first is cached
    assert rebuilt is not None
    assert rebuilt is not first
    assert FakeEmbyGateway.instances == [first, rebuilt]
    assert [(item.base_url, item.api_key) for item in FakeEmbyGateway.instances] == [
        ("http://emby.local", "api-key"),
        ("http://emby.local", "api-key"),
    ]
    assert registry._emby_ops is rebuilt
