from __future__ import annotations

import pytest

import crawler.fetchers.http as http_module
from crawler.fetchers.http import HttpFetcher


class _FakeHeaders(dict[str, str]):
    def __init__(self, *args, set_cookie_values: list[str] | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._set_cookie_values = list(set_cookie_values or [])

    def get_list(self, key: str) -> list[str]:
        if key.lower() == "set-cookie":
            return list(self._set_cookie_values)
        return []


class _FakeCookies(dict[str, str]):
    pass


class _FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        url: str = "https://mirror.example.com/thread-1001",
        headers: _FakeHeaders | None = None,
        text: str = "<html><body>ok</body></html>",
        body: bytes = b"payload-bytes",
        cookies: dict[str, str] | None = None,
        text_error: Exception | None = None,
        body_error: Exception | None = None,
    ) -> None:
        self.status_code = status_code
        self.url = url
        self.headers = headers or _FakeHeaders({"content-type": "text/html; charset=utf-8"}, set_cookie_values=["cf_clearance=token; Path=/; HttpOnly"])
        self._text = text
        self._body = body
        self.cookies = _FakeCookies(cookies or {"cf_clearance": "token"})
        self._text_error = text_error
        self._body_error = body_error
        self.closed = False

    @property
    def text(self) -> str:
        if self._text_error is not None:
            raise self._text_error
        return self._text

    @property
    def content(self) -> bytes:
        if self._body_error is not None:
            raise self._body_error
        return self._body

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_http_fetcher_get_text_response_and_legacy_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    responses = iter(
        [
            _FakeResponse(status_code=207),
            _FakeResponse(status_code=208, text="<html><body>legacy</body></html>"),
        ]
    )

    async def _fake_get_client(*, user_agent: str | None, proxy_url: str | None, timeout_s: float):
        calls.append({"kind": "client", "user_agent": user_agent, "proxy_url": proxy_url, "timeout_s": timeout_s})
        return object()

    async def _fake_request(client, *, method: str, url: str, headers, timeout: float):  # type: ignore[no-untyped-def]
        del client
        calls.append({"kind": "request", "method": method, "url": url, "headers": dict(headers or {}), "timeout": timeout})
        return next(responses)

    monkeypatch.setattr(http_module, "get_crawler_http_client", _fake_get_client)
    monkeypatch.setattr(http_module, "async_request_with_retry", _fake_request)

    fetcher = HttpFetcher(user_agent="UA/1.0", proxy_url="http://proxy.example.com:8080", timeout_s=8.0)

    rich = await fetcher.get_text_response(
        "https://sehuatang.org/thread-1001-1-1.html",
        headers={"X-Test": "1"},
        cookies={"sid": "cookie-1"},
        timeout=9.0,
    )
    legacy = await fetcher.get_text(
        "https://sehuatang.org/thread-1001-1-1.html",
        headers={"X-Test": "2"},
        cookies={"sid": "cookie-2"},
        timeout=10.0,
    )

    assert rich.status == 207
    assert rich.final_url == "https://mirror.example.com/thread-1001"
    assert rich.headers["content-type"] == "text/html; charset=utf-8"
    assert rich.set_cookie_headers == ["cf_clearance=token; Path=/; HttpOnly"]
    assert rich.cookies == {"cf_clearance": "token"}
    assert rich.text == "<html><body>ok</body></html>"
    assert legacy == "<html><body>legacy</body></html>"
    assert calls == [
        {"kind": "client", "user_agent": "UA/1.0", "proxy_url": "http://proxy.example.com:8080", "timeout_s": 9.0},
        {
            "kind": "request",
            "method": "GET",
            "url": "https://sehuatang.org/thread-1001-1-1.html",
            "headers": {"X-Test": "1", "Cookie": "sid=cookie-1"},
            "timeout": 9.0,
        },
        {"kind": "client", "user_agent": "UA/1.0", "proxy_url": "http://proxy.example.com:8080", "timeout_s": 10.0},
        {
            "kind": "request",
            "method": "GET",
            "url": "https://sehuatang.org/thread-1001-1-1.html",
            "headers": {"X-Test": "2", "Cookie": "sid=cookie-2"},
            "timeout": 10.0,
        },
    ]


@pytest.mark.asyncio
async def test_http_fetcher_get_bytes_response_and_legacy_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    responses = iter(
        [
            _FakeResponse(status_code=206, body=b"torrent-bytes", headers=_FakeHeaders({"content-type": "application/x-bittorrent"}, set_cookie_values=[])),
            _FakeResponse(status_code=205, body=b"legacy-bytes", headers=_FakeHeaders({"content-type": "application/octet-stream"}, set_cookie_values=[])),
        ]
    )

    async def _fake_get_client(*, user_agent: str | None, proxy_url: str | None, timeout_s: float):
        calls.append({"kind": "client", "user_agent": user_agent, "proxy_url": proxy_url, "timeout_s": timeout_s})
        return object()

    async def _fake_request(client, *, method: str, url: str, headers, timeout: float):  # type: ignore[no-untyped-def]
        del client
        calls.append({"kind": "request", "method": method, "url": url, "headers": dict(headers or {}), "timeout": timeout})
        return next(responses)

    monkeypatch.setattr(http_module, "get_crawler_http_client", _fake_get_client)
    monkeypatch.setattr(http_module, "async_request_with_retry", _fake_request)

    fetcher = HttpFetcher(user_agent="UA/2.0", proxy_url=None, timeout_s=6.0)

    rich = await fetcher.get_bytes_response(
        "https://sehuatang.org/download.php?id=1001",
        headers={"Accept": "application/x-bittorrent"},
        cookies={"sid": "cookie-3"},
        timeout=7.0,
    )
    legacy = await fetcher.get_bytes(
        "https://sehuatang.org/download.php?id=1001",
        headers={"Accept": "application/octet-stream"},
        cookies={"sid": "cookie-4"},
        timeout=8.0,
    )

    assert rich.status == 206
    assert rich.final_url == "https://mirror.example.com/thread-1001"
    assert rich.headers["content-type"] == "application/x-bittorrent"
    assert rich.body == b"torrent-bytes"
    assert legacy == b"legacy-bytes"
    assert calls == [
        {"kind": "client", "user_agent": "UA/2.0", "proxy_url": None, "timeout_s": 7.0},
        {
            "kind": "request",
            "method": "GET",
            "url": "https://sehuatang.org/download.php?id=1001",
            "headers": {"Accept": "application/x-bittorrent", "Cookie": "sid=cookie-3"},
            "timeout": 7.0,
        },
        {"kind": "client", "user_agent": "UA/2.0", "proxy_url": None, "timeout_s": 8.0},
        {
            "kind": "request",
            "method": "GET",
            "url": "https://sehuatang.org/download.php?id=1001",
            "headers": {"Accept": "application/octet-stream", "Cookie": "sid=cookie-4"},
            "timeout": 8.0,
        },
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method_name", "response"),
    [
        ("get_text_response", _FakeResponse(text_error=RuntimeError("decode failed"))),
        ("get_bytes_response", _FakeResponse(body_error=RuntimeError("read failed"))),
    ],
)
async def test_http_fetcher_propagates_response_read_errors(
    monkeypatch: pytest.MonkeyPatch,
    method_name: str,
    response: _FakeResponse,
) -> None:
    async def _fake_get_client(*, user_agent: str | None, proxy_url: str | None, timeout_s: float):
        del user_agent, proxy_url, timeout_s
        return object()

    async def _fake_request(client, *, method: str, url: str, headers, timeout: float):  # type: ignore[no-untyped-def]
        del client, method, url, headers, timeout
        return response

    monkeypatch.setattr(http_module, "get_crawler_http_client", _fake_get_client)
    monkeypatch.setattr(http_module, "async_request_with_retry", _fake_request)

    fetcher = HttpFetcher(timeout_s=5.0)

    with pytest.raises(RuntimeError):
        await getattr(fetcher, method_name)("https://sehuatang.org/thread-1001-1-1.html")

    assert response.closed is True
