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
                "mode": "stealth",
                "page_state": "success",
                "status": 200,
                "html": "<html><body>ok-from-web-access</body></html>",
                "final_url": request.url,
                "metadata": {
                    "fetcher": "web_access",
                    "chain": "web_access",
                    "session_key": request.session_key,
                },
                "errors": [],
            },
        )()


@pytest.mark.asyncio
async def test_t66y_get_html_delegates_to_web_access_service(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakePageService()
    monkeypatch.setattr(t66y_module, "get_or_create_page_service", lambda ctx: service)
    plugin = T66yPlugin({})

    html = await plugin._get_html("https://t66y.com/thread0806.php")

    assert html == "<html><body>ok-from-web-access</body></html>"
    assert len(service.requests) == 1
    assert service.requests[0].source == "t66y"
    assert service.requests[0].purpose == "list"
