import asyncio
from datetime import datetime, timezone
from email.utils import format_datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from douban_hotlist import client, poll_fetch


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body,content_type",
    [
        ("{}", "application/json"),
        ("", "application/json"),
        ("<html>bad</html>", "text/html"),
        ('{"items": {}}', "application/json"),
        ('{"code": 500, "items": []}', "application/json"),
        ('{"error": "upstream failed", "items": []}', "application/json"),
        ('{"errors": ["unavailable"], "subject_collection_items": []}', "application/json"),
        ('{"success": false, "items": []}', "application/json"),
    ],
)
async def test_fetch_json_rejects_invalid_payload_and_closes_response(monkeypatch, body, content_type):
    response = httpx.Response(200, text=body, headers={"content-type": content_type})
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: response)) as cl:
        monkeypatch.setattr(client, "get_http_client", AsyncMock(return_value=cl))
        with pytest.raises(Exception, match="invalid_payload"):
            await client.fetch_json("https://m.douban.com/rexxar/api/items")
    assert response.is_closed


@pytest.mark.asyncio
async def test_proxy_request_failure_never_uses_shared_route(monkeypatch):
    real_client = httpx.AsyncClient
    calls = []

    def configure(**kwargs):
        calls.append(kwargs)
        return real_client(transport=httpx.MockTransport(lambda req: (_ for _ in ()).throw(httpx.ConnectError("unavailable", request=req))))

    shared = AsyncMock()
    monkeypatch.setattr(client, "get_settings", lambda: SimpleNamespace(DOUBAN_PROXY_URL="http://proxy.invalid:8080"))
    monkeypatch.setattr(client, "get_http_client", shared)
    monkeypatch.setattr(httpx, "AsyncClient", configure)
    with pytest.raises(Exception, match="network_error"):
        await client.fetch_text("https://movie.douban.com/subject/12345/")
    assert calls[0]["proxy"] == "http://proxy.invalid:8080"
    shared.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("target,reason", [("https://sec.douban.com/a", "challenge"), ("https://accounts.douban.com/login", "unauthorized")])
async def test_redirect_destination_cannot_be_a_success(monkeypatch, target, reason):
    calls = []

    def response(req):
        calls.append(str(req.url))
        return httpx.Response(200, text="<html>Continue</html>") if str(req.url) == target else httpx.Response(302, headers={"location": target})

    async with httpx.AsyncClient(transport=httpx.MockTransport(response), follow_redirects=True) as cl:
        monkeypatch.setattr(client, "get_http_client", AsyncMock(return_value=cl))
        with pytest.raises(Exception, match=reason):
            await client.fetch_text("https://movie.douban.com/subject/12345/")
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_poll_does_not_fallback_after_typed_rejection(monkeypatch):
    from douban_hotlist.request_control import DoubanFetchError

    monkeypatch.setattr(poll_fetch, "fetch_collection_items", AsyncMock(side_effect=DoubanFetchError("challenge", 300)))
    fallback = AsyncMock()
    monkeypatch.setattr(poll_fetch, "fetch_text", fallback)
    with pytest.raises(DoubanFetchError, match="challenge"):
        await poll_fetch.fetch_and_parse_page(list_key="movie_hot", list_url="https://m.douban.com/subject_collection/movie_hot")
    fallback.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("status,body,reason", [(401, "", "unauthorized"), (403, "", "unauthorized"), (500, "", "network_error")])
async def test_http_status_is_preserved_even_when_body_is_empty(monkeypatch, status, body, reason):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(status, text=body))) as cl:
        monkeypatch.setattr(client, "get_http_client", AsyncMock(return_value=cl))
        with pytest.raises(Exception, match=reason):
            await client.fetch_text("https://movie.douban.com/subject/12345/")


@pytest.mark.asyncio
async def test_first_rejection_stops_queued_requests_and_resumes_after_clock_advance(monkeypatch):
    from douban_hotlist.request_control import DoubanFetchError, RequestControl

    now, calls = [10.0], []
    control = RequestControl(limit=1, clock=lambda: now[0])
    monkeypatch.setattr(client, "get_request_control", lambda: control)

    async def request(req):
        calls.append(req.url.host)
        await asyncio.sleep(0)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200, text='{"items": []}', headers={"content-type": "application/json"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(request)) as cl:
        monkeypatch.setattr(client, "get_http_client", AsyncMock(return_value=cl))
        outcomes = await asyncio.gather(*(client.fetch_json("https://m.douban.com/rexxar/api/items") for _ in range(20)), return_exceptions=True)
        assert all(isinstance(result, DoubanFetchError) and result.reason == "rate_limited" for result in outcomes)
        assert len(calls) == 1
        now[0] += 3
        assert (await client.fetch_json("https://movie.douban.com/rexxar/api/items"))[1] == {"items": []}
        assert len(calls) == 2


@pytest.mark.asyncio
async def test_controller_cooldown_expires_and_retry_after_is_bounded():
    from douban_hotlist.request_control import DoubanFetchError, RequestControl, parse_retry_after

    now = [10.0]
    control = RequestControl(clock=lambda: now[0])
    async with control.permit("https://movie.douban.com/subject/1"):
        control.reject("https://movie.douban.com/subject/1", "challenge", 300)
    with pytest.raises(DoubanFetchError, match="challenge"):
        async with control.permit("https://m.douban.com/rexxar/api/items"):
            pytest.fail("cooldown must suppress all Douban hosts")
    now[0] += 301
    async with control.permit("https://m.douban.com/rexxar/api/items"):
        pass
    wall = datetime(2026, 11, 21, tzinfo=timezone.utc).timestamp()
    assert parse_retry_after("99999", wall_clock=lambda: wall) == 3600
    assert parse_retry_after("-1", wall_clock=lambda: wall) == 1
    assert parse_retry_after("inf", wall_clock=lambda: wall) == 300
    assert parse_retry_after(format_datetime(datetime.fromtimestamp(wall + 20, timezone.utc)), wall_clock=lambda: wall) == 20


@pytest.mark.asyncio
async def test_singleflight_waiter_cancellation_does_not_cancel_producer():
    from douban_hotlist.request_control import RequestControl

    control = RequestControl()
    started, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def produce():
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        return "subject"

    first = asyncio.create_task(control.singleflight("12345", produce))
    await started.wait()
    second = asyncio.create_task(control.singleflight("12345", produce))
    await asyncio.sleep(0)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    release.set()
    assert await second == "subject"
    assert calls == 1
    assert await control.singleflight("12345", produce) == "subject"
    assert calls == 2
