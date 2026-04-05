from __future__ import annotations

import importlib
import sys
from types import ModuleType

import pytest


@pytest.fixture(autouse=True)
def _reset_factory_clients() -> None:
    factory = importlib.import_module("services.dedup.factory")
    factory.reset_clients()
    yield
    factory.reset_clients()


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


def test_reset_clients_clears_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = importlib.import_module("services.dedup.factory")

    monkeypatch.setattr(factory, "_cloud115_client", object())
    monkeypatch.setattr(factory, "_cloud115_ops", object())
    monkeypatch.setattr(factory, "_emby_ops", object())

    factory.reset_clients()

    assert factory._cloud115_client is None
    assert factory._cloud115_ops is None
    assert factory._emby_ops is None


def test_force_new_rebuilds_cloud115_client(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = importlib.import_module("services.dedup.factory")
    fake_client_cls = _install_cloud115_client_module(monkeypatch)
    monkeypatch.setattr(factory, "_get_cloud115_cookie", lambda: "cookie-demo")

    first = factory.get_cloud115_client()
    cached = factory.get_cloud115_client()
    rebuilt = factory.get_cloud115_client(force_new=True)

    assert first is cached
    assert rebuilt is not None
    assert rebuilt is not first
    assert fake_client_cls.instances == [first, rebuilt]
    assert [client.cookie for client in fake_client_cls.instances] == ["cookie-demo", "cookie-demo"]
    assert factory._cloud115_client is rebuilt


def test_force_new_rebuilds_cloud115_file_ops_with_new_client(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = importlib.import_module("services.dedup.factory")
    fake_client_cls = _install_cloud115_client_module(monkeypatch)
    fake_batch_cls, fake_ops_cls = _install_cloud115_ops_module(monkeypatch)
    monkeypatch.setattr(factory, "_get_cloud115_cookie", lambda: "cookie-demo")

    first = factory.get_cloud115_file_ops()
    cached = factory.get_cloud115_file_ops()
    rebuilt = factory.get_cloud115_file_ops(force_new=True)

    assert first is cached
    assert rebuilt is not None
    assert rebuilt is not first
    assert fake_ops_cls.instances == [first, rebuilt]
    assert isinstance(first.config, fake_batch_cls)
    assert isinstance(rebuilt.config, fake_batch_cls)
    assert first.client._client is fake_client_cls.instances[0]
    assert rebuilt.client._client is fake_client_cls.instances[1]
    assert factory._cloud115_client is fake_client_cls.instances[1]
    assert factory._cloud115_ops is rebuilt


def test_force_new_rebuilds_emby_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = importlib.import_module("services.dedup.factory")

    class FakeEmbySpaceOps:
        instances: list["FakeEmbySpaceOps"] = []

        def __init__(self, base_url: str, api_key: str):
            self.base_url = base_url
            self.api_key = api_key
            self.instance_id = len(self.instances) + 1
            self.__class__.instances.append(self)

    monkeypatch.setattr(factory, "_get_emby_config", lambda: ("http://emby.local", "api-key"))
    monkeypatch.setattr(factory, "EmbySpaceOps", FakeEmbySpaceOps)

    first = factory.get_emby_ops()
    cached = factory.get_emby_ops()
    rebuilt = factory.get_emby_ops(force_new=True)

    assert first is cached
    assert rebuilt is not None
    assert rebuilt is not first
    assert FakeEmbySpaceOps.instances == [first, rebuilt]
    assert [(item.base_url, item.api_key) for item in FakeEmbySpaceOps.instances] == [
        ("http://emby.local", "api-key"),
        ("http://emby.local", "api-key"),
    ]
    assert factory._emby_ops is rebuilt
