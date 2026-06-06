from __future__ import annotations

import pytest

from crawler.fetchers.http import HttpTextResponse
from web_access.executors.http_executor import HttpExecutor
from web_access.models import PageRequest
from web_access.sessions import SessionContext


class _FakeFetcher:
    def __init__(self, response: HttpTextResponse | None = None) -> None:
        self.calls: list[dict[str, object]] = []
        self.response = response

    async def get_text_response(self, url: str, *, headers=None, cookies=None, timeout=None):  # type: ignore[no-untyped-def]
        self.calls.append(
            {
                "url": url,
                "headers": dict(headers or {}),
                "cookies": dict(cookies or {}),
                "timeout": timeout,
            }
        )
        if self.response is not None:
            return self.response
        return HttpTextResponse(
            status=207,
            final_url="https://mirror.example.com/thread-1001",
            headers={
                "content-type": "text/html; charset=utf-8",
                "x-response-id": "resp-1",
            },
            text=(
                "<html><body><span id='thread_subject'>OK</span>"
                "<td id='postmessage_100' class='t_f'>正文 magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678</td>"
                "</body></html>"
            ),
            set_cookie_headers=["cf_clearance=token; Path=/; HttpOnly"],
            cookies={"cf_clearance": "token"},
        )

    async def get_text(self, url: str, *, headers=None, cookies=None, timeout=None):  # type: ignore[no-untyped-def]
        del url, headers, cookies, timeout
        return "<html><body>legacy</body></html>"


@pytest.mark.asyncio
async def test_http_executor_uses_richer_response_and_injects_referer(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_fetcher = _FakeFetcher()
    monkeypatch.setattr("web_access.executors.http_executor.HttpFetcher", lambda **_: fake_fetcher)

    executor = HttpExecutor(base_ctx={"network_user_agent": "UA/1.0"})
    request = PageRequest(
        source="sehuatang",
        url="https://sehuatang.org/thread-1001-1-1.html",
        purpose="detail",
        referer="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        timeout_ms=9000,
        extra_headers={"X-Test": "1"},
    )
    session_ctx = SessionContext(session_key="sehuatang:http", mode="http")

    snapshot = await executor.run(request, session_ctx)

    assert fake_fetcher.calls == [
        {
            "url": request.url,
            "headers": {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
                "Upgrade-Insecure-Requests": "1",
                "X-Test": "1",
                "Referer": "https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
            },
            "cookies": {},
            "timeout": 9.0,
        }
    ]
    assert snapshot.ok is True
    assert snapshot.status == 207
    assert snapshot.final_url == "https://mirror.example.com/thread-1001"
    assert "thread_subject" in (snapshot.html or "")
    assert snapshot.metadata["status"] == 207
    assert snapshot.metadata["final_url"] == "https://mirror.example.com/thread-1001"
    assert snapshot.metadata["response_headers_sample"]["content-type"] == "text/html; charset=utf-8"
    assert snapshot.metadata["response_headers_sample"]["x-response-id"] == "resp-1"
    assert snapshot.metadata["cookies_updated"] is True


@pytest.mark.asyncio
async def test_http_executor_unknown_source_does_not_treat_nonempty_html_as_success(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_fetcher = _FakeFetcher(
        HttpTextResponse(
            status=200,
            final_url="https://example.com/challenge",
            headers={"content-type": "text/html"},
            text="<html><body>generic non-empty page</body></html>",
        )
    )
    monkeypatch.setattr("web_access.executors.http_executor.HttpFetcher", lambda **_: fake_fetcher)

    snapshot = await HttpExecutor().run(
        PageRequest(source="unknown-source", url="https://example.com/challenge", purpose="list"),
        SessionContext(session_key="unknown:http", mode="http"),
    )

    assert snapshot.ok is False
    assert snapshot.page_state == "unknown"
    assert snapshot.metadata["transport_ok"] is False


@pytest.mark.asyncio
async def test_http_executor_http_error_status_does_not_report_success(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_fetcher = _FakeFetcher(
        HttpTextResponse(
            status=403,
            final_url="https://sehuatang.org/thread-1001-1-1.html",
            headers={"content-type": "text/html"},
            text=(
                "<html><body><span id='thread_subject'>blocked</span>"
                "<td id='postmessage_100'>magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678</td>"
                "</body></html>"
            ),
        )
    )
    monkeypatch.setattr("web_access.executors.http_executor.HttpFetcher", lambda **_: fake_fetcher)

    snapshot = await HttpExecutor().run(
        PageRequest(source="sehuatang", url="https://sehuatang.org/thread-1001-1-1.html", purpose="detail"),
        SessionContext(session_key="sehuatang:http", mode="http"),
    )

    assert snapshot.ok is False
    assert snapshot.page_state == "http_error"
    assert snapshot.metadata["transport_ok"] is False
