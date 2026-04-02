import asyncio
from unittest.mock import AsyncMock, MagicMock

from forward_bridge import endpoints, routes
from forward_bridge.models import ForwardSubscribePayload


def run_async(coro):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _patch_login_route_dependencies(monkeypatch):
    monkeypatch.setattr(routes, "get_mediahelp_base", lambda: "http://mediahelp.local")
    monkeypatch.setattr(routes, "login_mediahelp", AsyncMock(return_value=True))
    monkeypatch.setattr(routes, "notify_mediahelp", AsyncMock(return_value=None))
    monkeypatch.setattr(routes.asyncio, "to_thread", AsyncMock(return_value=None))
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock(return_value=None))


def _patch_subscribe_list_dependencies(monkeypatch):
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(routes, "get_subscriptions_snapshot", lambda: {})


def test_login_access_token_delegates_to_canonical_handler(monkeypatch):
    _patch_login_route_dependencies(monkeypatch)
    request = MagicMock()
    request.form = AsyncMock(return_value={"username": "demo", "password": "secret"})
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_login_access_token", handler, raising=False)

    result = run_async(routes.login_access_token(request))

    assert result is sentinel
    handler.assert_awaited_once_with(request)


def test_forward_user_subscribe_list_delegates_to_canonical_handler(monkeypatch):
    _patch_subscribe_list_dependencies(monkeypatch)
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_forward_user_subscribe_list", handler, raising=False)

    result = run_async(routes.forward_user_subscribe_list("demo-user", refresh=True))

    assert result is sentinel
    handler.assert_awaited_once_with("demo-user", refresh=True)


def test_forward_subscribe_delegates_to_canonical_handler(monkeypatch):
    payload = ForwardSubscribePayload(tmdbid="-1")
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_forward_subscribe", handler, raising=False)

    result = run_async(routes.forward_subscribe(payload))

    assert result is sentinel
    handler.assert_awaited_once_with(payload)


def test_forward_unsubscribe_delegates_to_canonical_handler(monkeypatch):
    payload = ForwardSubscribePayload(tmdbid="invalid-tmdbid")
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_forward_unsubscribe", handler, raising=False)

    result = run_async(routes.forward_unsubscribe(payload))

    assert result is sentinel
    handler.assert_awaited_once_with(payload)


def test_forward_unsubscribe_by_mediaid_delegates_to_canonical_handler(monkeypatch):
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_forward_unsubscribe_by_mediaid", handler, raising=False)

    result = run_async(routes.forward_unsubscribe_by_mediaid("bad-mediaid", season=2))

    assert result is sentinel
    handler.assert_awaited_once_with("bad-mediaid", season=2)


def test_forward_subscribe_status_delegates_to_canonical_handler(monkeypatch):
    sentinel = object()
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_forward_subscribe_status", handler, raising=False)

    result = run_async(routes.forward_subscribe_status("bad-mediaid", season=1, refresh=True))

    assert result is sentinel
    handler.assert_awaited_once_with("bad-mediaid", season=1, refresh=True)


class _FakeResponse:
    def __init__(self, status_code=200, text=""):
        self.status_code = status_code
        self.text = text

    async def aclose(self):
        return None


def test_mh_execute_subscription_uses_shared_execute_url_helper(monkeypatch):
    calls = []
    requested_urls = []

    def fake_build_subscription_execute_url(uuid: str) -> str:
        calls.append(uuid)
        return f"BUILT:{uuid}"

    async def fake_mh_request(method: str, url: str, **kwargs):
        requested_urls.append(url)
        return _FakeResponse(status_code=200, text='{"code":0,"message":"executed"}')

    monkeypatch.setattr(endpoints, "build_subscription_execute_url", fake_build_subscription_execute_url, raising=False)
    monkeypatch.setattr(endpoints, "mh_request", fake_mh_request)
    monkeypatch.setattr(endpoints, "safe_json", lambda *args, **kwargs: ({"code": 0, "message": "executed"}, None))
    monkeypatch.setattr(endpoints, "mh_abs_url", lambda path: f"ABS:{path}")

    ok, detail = run_async(endpoints.mh_execute_subscription("demo-uuid"))

    assert (ok, detail) == (True, "executed")
    assert calls == ["demo-uuid"]
    assert requested_urls == ["BUILT:demo-uuid"]
