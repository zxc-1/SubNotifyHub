from __future__ import annotations

import pytest

import services.mediahelp.usecases as mediahelp_usecases


@pytest.mark.asyncio
async def test_mediahelp_login_returns_original_error_when_post_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, object]] = []

    class _FakeClient:
        async def post(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            calls.append(("post", (args, kwargs)))
            raise RuntimeError("boom")

        async def aclose(self) -> None:
            calls.append(("aclose", None))

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "https://mediahelp.example")

    async def _get_http_client():
        return _FakeClient()

    async def _notify_mediahelp(*args, **kwargs):
        return None

    monkeypatch.setattr(mediahelp_usecases, "get_http_client", _get_http_client)
    monkeypatch.setattr(mediahelp_usecases, "notify_mediahelp", _notify_mediahelp)
    monkeypatch.setattr(mediahelp_usecases, "log_run", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases, "log_ok", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases, "get_trace_id", lambda: "trace-1")
    monkeypatch.setattr(mediahelp_usecases.logger, "warn", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases.logger, "warn_once", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases.logger, "fail", lambda *args, **kwargs: None)

    result = await mediahelp_usecases.login({"username": "alice", "password": "secret"})

    assert result == {"ok": False, "detail": "boom"}
    assert calls == [("post", (("https://mediahelp.example/api/v1/auth/login",), {"json": {"username": "alice", "password": "secret"}}))]


@pytest.mark.asyncio
async def test_mediahelp_login_preserves_http_error_when_failure_notification_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    class _FakeResponse:
        status_code = 401

        def json(self):  # type: ignore[no-untyped-def]
            raise AssertionError("non-200 login response should not parse json")

        async def aclose(self) -> None:
            calls.append("aclose")

    class _FakeClient:
        async def post(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            calls.append(("post", (args, kwargs)))
            return _FakeResponse()

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "https://mediahelp.example")

    async def _get_http_client():
        return _FakeClient()

    async def _notify_mediahelp(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(("notify", args, kwargs))
        raise OSError("notify down")

    monkeypatch.setattr(mediahelp_usecases, "get_http_client", _get_http_client)
    monkeypatch.setattr(mediahelp_usecases, "notify_mediahelp", _notify_mediahelp)
    monkeypatch.setattr(mediahelp_usecases, "log_run", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases, "log_ok", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases, "get_trace_id", lambda: "trace-1")
    monkeypatch.setattr(mediahelp_usecases.logger, "warn", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases.logger, "warn_once", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases.logger, "fail", lambda *args, **kwargs: None)

    result = await mediahelp_usecases.login({"username": "alice", "password": "secret"})

    assert result == {"ok": False, "detail": "http_401"}
    assert "aclose" in calls
