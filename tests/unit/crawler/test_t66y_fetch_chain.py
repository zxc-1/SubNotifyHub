from __future__ import annotations

import pytest

from crawler.plugins import t66y as t66y_module
from crawler.plugins.t66y import T66yPlugin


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
                "mode": "http",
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
                    "requested_mode": "auto",
                },
                "errors": [],
            },
        )()


@pytest.mark.asyncio
async def test_t66y_get_html_routes_site_and_rmdown_urls_with_correct_purpose(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakePageService()
    monkeypatch.setattr(t66y_module, "get_or_create_page_service", lambda ctx: service)
    plugin = T66yPlugin({"t66y_base_url": "https://t66y.com"})

    await plugin._get_html("https://t66y.com/thread0806.php?fid=26&page=1", referer="https://t66y.com/index.php")
    await plugin._get_html("https://t66y.com/htm_data/2605/26/7261777.html", referer="https://t66y.com/thread0806.php?fid=26&page=1")
    await plugin._get_html(
        "https://www.rmdown.com/link.php?hash=2626cf787f0e1e33904883c1345b67354ec47f89058",
        referer="https://t66y.com/htm_data/2605/26/7261777.html",
    )
    await plugin._get_html(
        "https://rmdown.com/download.php?action=magnet&ref=2626cf787f0e1e33904883c1345b67354ec47f89058&reff=5e9780f9|7763d5be|707f2fa5",
        referer="https://www.rmdown.com/link.php?hash=2626cf787f0e1e33904883c1345b67354ec47f89058",
    )

    assert [request.purpose for request in service.requests] == ["list", "detail", "page", "page"]
    assert [request.session_key for request in service.requests] == [
        "t66y:t66y.com",
        "t66y:t66y.com",
        "t66y:www.rmdown.com",
        "t66y:rmdown.com",
    ]
