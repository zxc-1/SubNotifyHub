from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from forward_bridge import client
from forward_bridge.auth import MediaHelpLoginOutcome


@pytest.mark.asyncio
async def test_mh_request_retries_when_401_response_close_raises_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        def __init__(self, status_code: int, *, close_error: Exception | None = None) -> None:
            self.status_code = status_code
            self.close_error = close_error
            self.close_calls = 0

        async def aclose(self) -> None:
            self.close_calls += 1
            if self.close_error is not None:
                raise self.close_error

    first = FakeResponse(401, close_error=httpx.HTTPError("close failed"))
    second = FakeResponse(200)
    responses = [first, second]
    requested_headers: list[dict[str, str]] = []

    async def fake_request_with_retry(*_args: Any, **kwargs: Any) -> FakeResponse:
        requested_headers.append(dict(kwargs.get("headers") or {}))
        return responses.pop(0)

    async def fake_get_client() -> object:
        return object()

    monkeypatch.setattr(client, "get_client", fake_get_client)
    monkeypatch.setattr(client, "mh_abs_url", lambda path: f"http://mediahelp.local{path}")
    monkeypatch.setattr(client, "mediahelp_headers", lambda with_auth=True: {"Authorization": "Bearer fresh" if with_auth else ""})

    async def fake_login_mediahelp(*_args: Any, **_kwargs: Any) -> MediaHelpLoginOutcome:
        return MediaHelpLoginOutcome(ok=True)

    async def fake_notify_mediahelp(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(client, "get_mediahelp_state", lambda: SimpleNamespace(login_username="demo", login_password="secret"))
    monkeypatch.setattr(client, "login_mediahelp_outcome", fake_login_mediahelp)
    monkeypatch.setattr(client, "notify_mediahelp", fake_notify_mediahelp)
    monkeypatch.setattr(client, "async_request_with_retry", fake_request_with_retry)

    result = await client.mh_request("GET", "/api/demo")

    assert result is second
    assert first.close_calls == 1
    assert len(requested_headers) == 2


@pytest.mark.asyncio
async def test_mh_request_uses_default_retry_config_when_settings_runtime_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        status_code = 200

    captured: dict[str, Any] = {}

    async def fake_get_client() -> object:
        return object()

    async def fake_request_with_retry(*_args: Any, **kwargs: Any) -> FakeResponse:
        captured.update(kwargs)
        return FakeResponse()

    def settings_runtime_raises() -> object:
        raise RuntimeError("settings unavailable")

    import settings.runtime

    monkeypatch.setattr(settings.runtime, "get_settings", settings_runtime_raises)
    monkeypatch.setattr(client, "get_client", fake_get_client)
    monkeypatch.setattr(client, "mh_abs_url", lambda path: f"http://mediahelp.local{path}")
    monkeypatch.setattr(client, "mediahelp_headers", lambda with_auth=True: {})
    monkeypatch.setattr(client, "async_request_with_retry", fake_request_with_retry)

    response = await client.mh_request("GET", "/api/demo")

    assert response.status_code == 200
    assert captured["max_attempts"] == 3
    assert captured["timeout"] == 15.0
    assert captured["backoff"] == (0.0, 1.0)


@pytest.mark.asyncio
async def test_mh_request_retries_when_401_notify_raises_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code
            self.close_calls = 0

        async def aclose(self) -> None:
            self.close_calls += 1

    first = FakeResponse(401)
    second = FakeResponse(200)
    responses = [first, second]
    login_calls = 0
    notify_events: list[str] = []

    async def fake_get_client() -> object:
        return object()

    async def fake_request_with_retry(*_args: Any, **_kwargs: Any) -> FakeResponse:
        return responses.pop(0)

    async def fake_login_mediahelp(*_args: Any, **_kwargs: Any) -> MediaHelpLoginOutcome:
        nonlocal login_calls
        login_calls += 1
        return MediaHelpLoginOutcome(ok=True)

    async def fake_notify_mediahelp(event: str, *_args: Any, **_kwargs: Any) -> None:
        notify_events.append(event)
        if event == "mediahelp_not_authenticated":
            raise httpx.HTTPError("notify failed")

    monkeypatch.setattr(client, "get_client", fake_get_client)
    monkeypatch.setattr(client, "mh_abs_url", lambda path: f"http://mediahelp.local{path}")
    monkeypatch.setattr(client, "mediahelp_headers", lambda with_auth=True: {"Authorization": "Bearer fresh"})
    monkeypatch.setattr(client, "get_mediahelp_state", lambda: SimpleNamespace(login_username="demo", login_password="secret"))
    monkeypatch.setattr(client, "login_mediahelp_outcome", fake_login_mediahelp)
    monkeypatch.setattr(client, "notify_mediahelp", fake_notify_mediahelp)
    monkeypatch.setattr(client, "async_request_with_retry", fake_request_with_retry)

    result = await client.mh_request("GET", "/api/demo")

    assert result is second
    assert first.close_calls == 1
    assert login_calls == 1
    assert notify_events == ["mediahelp_not_authenticated", "mediahelp_login_success"]


@pytest.mark.asyncio
async def test_mh_request_retries_when_login_success_notify_raises_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code

        async def aclose(self) -> None:
            return None

    second = FakeResponse(200)
    responses = [FakeResponse(401), second]
    login_calls = 0
    notify_events: list[str] = []

    async def fake_get_client() -> object:
        return object()

    async def fake_request_with_retry(*_args: Any, **_kwargs: Any) -> FakeResponse:
        return responses.pop(0)

    async def fake_login_mediahelp(*_args: Any, **_kwargs: Any) -> MediaHelpLoginOutcome:
        nonlocal login_calls
        login_calls += 1
        return MediaHelpLoginOutcome(ok=True)

    async def fake_notify_mediahelp(event: str, *_args: Any, **_kwargs: Any) -> None:
        notify_events.append(event)
        if event == "mediahelp_login_success":
            raise httpx.HTTPError("notify failed")

    monkeypatch.setattr(client, "get_client", fake_get_client)
    monkeypatch.setattr(client, "mh_abs_url", lambda path: f"http://mediahelp.local{path}")
    monkeypatch.setattr(client, "mediahelp_headers", lambda with_auth=True: {"Authorization": "Bearer fresh"})
    monkeypatch.setattr(client, "get_mediahelp_state", lambda: SimpleNamespace(login_username="demo", login_password="secret"))
    monkeypatch.setattr(client, "login_mediahelp_outcome", fake_login_mediahelp)
    monkeypatch.setattr(client, "notify_mediahelp", fake_notify_mediahelp)
    monkeypatch.setattr(client, "async_request_with_retry", fake_request_with_retry)

    result = await client.mh_request("GET", "/api/demo")

    assert result is second
    assert login_calls == 1
    assert notify_events == ["mediahelp_not_authenticated", "mediahelp_login_success"]


@pytest.mark.asyncio
async def test_mh_request_returns_original_401_when_login_failed_notify_raises_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code
            self.close_calls = 0

        async def aclose(self) -> None:
            self.close_calls += 1

    first = FakeResponse(401)
    calls = 0
    login_calls = 0
    notify_events: list[str] = []

    async def fake_get_client() -> object:
        return object()

    async def fake_request_with_retry(*_args: Any, **_kwargs: Any) -> FakeResponse:
        nonlocal calls
        calls += 1
        return first

    async def fake_login_mediahelp(*_args: Any, **_kwargs: Any) -> MediaHelpLoginOutcome:
        nonlocal login_calls
        login_calls += 1
        return MediaHelpLoginOutcome(ok=False)

    async def fake_notify_mediahelp(event: str, *_args: Any, **_kwargs: Any) -> None:
        notify_events.append(event)
        if event == "mediahelp_login_failed":
            raise httpx.HTTPError("notify failed")

    monkeypatch.setattr(client, "get_client", fake_get_client)
    monkeypatch.setattr(client, "mh_abs_url", lambda path: f"http://mediahelp.local{path}")
    monkeypatch.setattr(client, "mediahelp_headers", lambda with_auth=True: {"Authorization": "Bearer stale"})
    monkeypatch.setattr(client, "get_mediahelp_state", lambda: SimpleNamespace(login_username="demo", login_password="secret"))
    monkeypatch.setattr(client, "login_mediahelp_outcome", fake_login_mediahelp)
    monkeypatch.setattr(client, "notify_mediahelp", fake_notify_mediahelp)
    monkeypatch.setattr(client, "async_request_with_retry", fake_request_with_retry)

    result = await client.mh_request("GET", "/api/demo")

    assert result is first
    assert first.close_calls == 0
    assert calls == 1
    assert login_calls == 1
    assert notify_events == ["mediahelp_not_authenticated", "mediahelp_login_failed"]
