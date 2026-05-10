from __future__ import annotations

import pytest

from crawler.models.types import Candidate
from crawler.plugins import x1080x as x1080x_module
from crawler.plugins.x1080x import X1080xPlugin


class _FakePageService:
    def __init__(self) -> None:
        self.requests: list[object] = []

    async def open(self, request):  # type: ignore[no-untyped-def]
        self.requests.append(request)
        return type(
            "_Snapshot",
            (),
            {
                "ok": True,
                "mode": "stealth",
                "page_state": "success",
                "status": 200,
                "html": "<html><body>ok-from-web-access</body></html>",
                "final_url": request.url,
                "metadata": {
                    "fetcher": "web_access",
                    "chain": "web_access",
                    "fallback": False,
                    "fallback_reason": "",
                    "session_key": request.session_key,
                    "wait_selector": request.wait_selector,
                },
                "errors": [],
            },
        )()


def test_x1080x_plugin_prefers_http_queue_for_discover_and_detail() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})

    assert plugin.prefer_queue == "http"
    assert plugin.prefer_detail_queue == "http"


@pytest.mark.asyncio
async def test_x1080x_fetch_html_always_uses_web_access_and_passes_list_wait_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakePageService()
    monkeypatch.setattr(x1080x_module, "get_or_create_page_service", lambda ctx: service)
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})

    html, meta = await plugin._fetch_html_with_meta(
        {},
        "https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        referer="https://agaghhh.cc/forum.php",
    )

    assert "ok-from-web-access" in html
    request = service.requests[0]
    assert request.source == "x1080x"
    assert request.purpose == "list"
    assert str(request.wait_selector or "")
    assert request.runtime_hints["wait_selector_timeout_ms"] == 8000
    assert meta["fetcher"] == "web_access"
    assert meta["chain"] == "web_access"


@pytest.mark.asyncio
async def test_x1080x_fetch_html_always_uses_web_access_and_passes_detail_wait_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakePageService()
    monkeypatch.setattr(x1080x_module, "get_or_create_page_service", lambda ctx: service)
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})

    await plugin._fetch_html_with_meta(
        {},
        "https://agaghhh.cc/forum.php?mod=viewthread&tid=123&page=1",
        referer="https://agaghhh.cc/forum.php",
    )

    request = service.requests[0]
    assert request.purpose == "detail"
    assert request.wait_selector == "body"
    assert request.runtime_hints["wait_selector_timeout_ms"] == 8000


@pytest.mark.asyncio
async def test_x1080x_fetch_html_reuses_same_web_access_session_for_list_and_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakePageService()
    monkeypatch.setattr(x1080x_module, "get_or_create_page_service", lambda ctx: service)
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})

    await plugin._fetch_html_with_meta(
        {},
        "https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        referer="https://agaghhh.cc/forum.php",
    )
    await plugin._fetch_html_with_meta(
        {},
        "https://agaghhh.cc/forum.php?mod=viewthread&tid=123&page=1",
        referer="https://agaghhh.cc/forum.php",
    )

    assert len(service.requests) == 2
    assert service.requests[0].purpose == "list"
    assert service.requests[1].purpose == "detail"
    assert service.requests[0].session_key == "x1080x:agaghhh.cc"
    assert service.requests[1].session_key == "x1080x:agaghhh.cc"


@pytest.mark.asyncio
async def test_x1080x_fetch_detail_records_archive_and_detail_trace() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    tid = "1030288"
    archive_url = f"https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid={tid}"
    detail_url = f"https://agaghhh.cc/forum.php?mod=viewthread&tid={tid}"
    magnet = "magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678"

    async def fake_fetch(ctx, url, *, referer=None):  # type: ignore[no-untyped-def]
        if url == archive_url:
            return "<html><body>no magnet</body></html>", {"success": True, "blocker": "success", "status": 200}
        if url == detail_url:
            return f"<html><body>{magnet}</body></html>", {"success": True, "blocker": "success", "status": 200}
        raise AssertionError(url)

    plugin._fetch_html_with_meta = fake_fetch  # type: ignore[assignment]
    ctx: dict[str, object] = {}
    item = await plugin.fetch_detail(ctx, Candidate(external_id=tid, detail_url=detail_url, meta={}))

    assert item.magnet == magnet
    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert [trace.step for trace in attempts] == ["archive", "detail"]
    assert attempts[0].html_len > 0 and attempts[0].magnet_count == 0
    assert attempts[1].magnet_count == 1
