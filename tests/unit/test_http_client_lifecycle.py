from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
async def test_make_http_client_applies_http_default_timeout_to_connect_phase(monkeypatch) -> None:
    from core.http import clients
    from settings.timeouts import TimeoutCategory

    def fake_get_timeout(category: TimeoutCategory) -> float:
        assert category is TimeoutCategory.HTTP_DEFAULT
        return 1.25

    monkeypatch.setattr(clients, "get_timeout", fake_get_timeout)

    client = clients._make_client()
    try:
        assert client.timeout.connect == 1.25
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_get_http_client_recreates_client_after_settings_reload_publish(monkeypatch) -> None:
    from core.http import clients
    from settings.runtime_reload import get_settings_bus

    class FakeClient:
        def __init__(self, name: str) -> None:
            self.name = name
            self.closed = False

        async def aclose(self) -> None:
            self.closed = True

    await clients.close_http_client()
    made: list[FakeClient] = []

    def make_client() -> FakeClient:
        client = FakeClient(f"client-{len(made)}")
        made.append(client)
        return client

    monkeypatch.setattr(clients, "_make_client", make_client)

    try:
        first = await clients.get_http_client()
        assert await clients.get_http_client() is first

        get_settings_bus().publish()

        second = await clients.get_http_client()

        assert second is not first
        assert first.closed is False
        assert made == [first, second]
    finally:
        await clients.close_http_client()

    assert all(client.closed for client in made)


@pytest.mark.asyncio
async def test_get_http_client_retires_reloaded_client_until_explicit_shutdown(monkeypatch) -> None:
    from core.http import clients
    from settings.runtime_reload import get_settings_bus

    class FakeClient:
        def __init__(self, name: str) -> None:
            self.name = name
            self.closed = False

        async def aclose(self) -> None:
            self.closed = True

    await clients.close_http_client()
    made: list[FakeClient] = []

    def make_client() -> FakeClient:
        client = FakeClient(f"client-{len(made)}")
        made.append(client)
        return client

    monkeypatch.setattr(clients, "_make_client", make_client)

    first = await clients.get_http_client()
    try:
        get_settings_bus().publish()

        second = await clients.get_http_client()

        assert second is not first
        assert first.closed is False
        assert made == [first, second]
    finally:
        await clients.close_http_client()

    assert first.closed is True
    assert made[-1].closed is True


@pytest.mark.asyncio
async def test_get_http_client_closes_reloaded_client_after_retire_grace_period(monkeypatch) -> None:
    from core.http import clients
    from settings.runtime_reload import get_settings_bus

    class FakeClient:
        def __init__(self, name: str) -> None:
            self.name = name
            self.closed = False

        async def aclose(self) -> None:
            self.closed = True

    await clients.close_http_client()
    made: list[FakeClient] = []

    def make_client() -> FakeClient:
        client = FakeClient(f"client-{len(made)}")
        made.append(client)
        return client

    monkeypatch.setattr(clients, "_make_client", make_client)
    monkeypatch.setattr(clients, "_HTTP_CLIENT_RETIRE_GRACE_SEC", 0.0, raising=False)

    first = await clients.get_http_client()
    try:
        get_settings_bus().publish()

        second = await clients.get_http_client()

        assert second is not first
        assert first.closed is False

        await asyncio.sleep(0)

        assert first.closed is True
        assert second.closed is False
    finally:
        await clients.close_http_client()


@pytest.mark.asyncio
async def test_get_http_client_shutdown_retries_failed_retired_client_auto_close(monkeypatch) -> None:
    from core.http import clients
    from settings.runtime_reload import get_settings_bus

    class FakeClient:
        def __init__(self, name: str, *, fail_first_close: bool = False) -> None:
            self.name = name
            self.closed = False
            self.close_calls = 0
            self._fail_first_close = fail_first_close

        async def aclose(self) -> None:
            self.close_calls += 1
            if self._fail_first_close and self.close_calls == 1:
                raise RuntimeError("close failed once")
            self.closed = True

    await clients.close_http_client()
    made: list[FakeClient] = []

    def make_client() -> FakeClient:
        client = FakeClient(f"client-{len(made)}", fail_first_close=(not made))
        made.append(client)
        return client

    monkeypatch.setattr(clients, "_make_client", make_client)
    monkeypatch.setattr(clients, "_HTTP_CLIENT_RETIRE_GRACE_SEC", 0.0, raising=False)

    first = await clients.get_http_client()
    get_settings_bus().publish()

    second = await clients.get_http_client()
    assert second is not first

    await asyncio.sleep(0)

    assert first.close_calls == 1
    assert first.closed is False

    await clients.close_http_client()

    assert first.close_calls == 2
    assert first.closed is True
    assert second.closed is True


@pytest.mark.asyncio
async def test_close_all_http_clients_closes_every_tracked_loop_client(monkeypatch) -> None:
    from core.http import clients

    class FakeClient:
        def __init__(self, name: str) -> None:
            self.name = name
            self.closed = False

        async def aclose(self) -> None:
            self.closed = True

    await clients.close_all_http_clients()
    loop = asyncio.get_running_loop()
    current = FakeClient("current")
    retired = FakeClient("retired")
    clients._clients[loop] = current
    clients._retired_clients[loop] = [retired]
    clients._client_versions[loop] = (1, 2.0)

    await clients.close_all_http_clients()

    assert current.closed is True
    assert retired.closed is True
    assert list(clients._clients.values()) == []
    assert list(clients._retired_clients.values()) == []
    assert list(clients._client_versions.values()) == []


@pytest.mark.asyncio
async def test_close_all_http_clients_clears_urllib3_default_pools(monkeypatch) -> None:
    import urllib3
    import urllib3_future

    from core.http import clients

    class FakeDefaultPool:
        def __init__(self) -> None:
            self.clear_calls = 0

        def clear(self) -> None:
            self.clear_calls += 1

    urllib3_pool = FakeDefaultPool()
    urllib3_future_pool = FakeDefaultPool()
    monkeypatch.setattr(urllib3, "_DEFAULT_POOL", urllib3_pool, raising=False)
    monkeypatch.setattr(urllib3_future, "_DEFAULT_POOL", urllib3_future_pool, raising=False)

    await clients.close_all_http_clients()

    assert urllib3_pool.clear_calls == 1
    assert urllib3_future_pool.clear_calls == 1
    assert urllib3._DEFAULT_POOL is not urllib3_pool
    assert urllib3_future._DEFAULT_POOL is not urllib3_future_pool
    urllib3._DEFAULT_POOL.clear()
    urllib3_future._DEFAULT_POOL.clear()


@pytest.mark.asyncio
async def test_close_all_http_clients_neutralizes_urllib3_future_request_pool_destructor(monkeypatch) -> None:
    from urllib3_future import poolmanager
    from urllib3_future.util import traffic_police

    from core.http import clients

    default_pool = poolmanager.PoolManager(num_pools=1)
    fake_request_module = SimpleNamespace(_DEFAULT_POOL=default_pool)
    monkeypatch.setitem(sys.modules, "urllib3_future_request", fake_request_module)
    monkeypatch.setattr(poolmanager.PoolManager, "__del__", poolmanager.PoolManager.clear, raising=False)

    await clients.close_all_http_clients()

    monkeypatch.setattr(traffic_police, "get_ident", None)
    default_pool.__del__()


@pytest.mark.asyncio
async def test_close_all_http_clients_closes_urllib3_future_request_async_pool(monkeypatch) -> None:
    from core.http import clients

    class FakeDefaultAsyncPool:
        def __init__(self) -> None:
            self.clear_calls = 0

        async def clear(self) -> None:
            self.clear_calls += 1

    async_pool = FakeDefaultAsyncPool()
    fake_request_module = SimpleNamespace(_DEFAULT_ASYNC_POOL=async_pool)
    monkeypatch.setitem(sys.modules, "urllib3_future_request", fake_request_module)

    await clients.close_all_http_clients()

    assert async_pool.clear_calls == 1
    assert fake_request_module._DEFAULT_ASYNC_POOL is not async_pool
