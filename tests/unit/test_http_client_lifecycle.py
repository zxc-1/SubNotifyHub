from __future__ import annotations

import asyncio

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
