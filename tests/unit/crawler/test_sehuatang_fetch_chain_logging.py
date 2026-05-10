from __future__ import annotations

from pathlib import Path

import pytest

from crawler.models.types import Candidate
from crawler.plugins import sehuatang as sehuatang_module
from crawler.plugins.sehuatang import SehuatangPlugin

_FIXTURES = Path(__file__).parent / "fixtures" / "sehuatang"


def _read(name: str) -> str:
    return (_FIXTURES / name).read_text(encoding="utf-8")


class _FakePageService:
    def __init__(self, html: str) -> None:
        self.html = html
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
                "html": self.html,
                "final_url": request.url,
                "status": 200,
                "metadata": {
                    "fetcher": "web_access",
                    "chain": "web_access",
                    "fallback": False,
                    "fallback_reason": "",
                    "session_key": request.session_key,
                },
                "errors": [],
            },
        )()


@pytest.mark.asyncio
async def test_fetch_html_uses_web_access_for_list_page(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakePageService(_read("forum_list_ok.html"))
    plugin = SehuatangPlugin(
        {
            "sehuatang_domain": "https://sehuatang.org",
            "sehuatang_section_map": {"国产原创": 2},
        }
    )

    monkeypatch.setattr(sehuatang_module, "get_or_create_page_service", lambda ctx: service)

    url = "https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1"
    html, meta = await plugin._fetch_html(
        {"network_user_agent": "Mozilla/5.0 Test"},
        url,
    )

    assert "第一帖标题" in html
    assert meta["fetcher"] == "web_access"
    assert meta["chain"] == "web_access"
    assert meta["wait_target"] == "tbody[id^='normalthread_']"
    assert service.requests[0].purpose == "list"
    assert service.requests[0].wait_selector == "tbody[id^='normalthread_']"


@pytest.mark.asyncio
async def test_fetch_html_uses_web_access_for_detail_page(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakePageService(_read("thread_detail_login_wall.html"))
    plugin = SehuatangPlugin(
        {
            "sehuatang_domain": "https://sehuatang.org",
            "sehuatang_section_map": {"国产原创": 2},
        }
    )

    monkeypatch.setattr(sehuatang_module, "get_or_create_page_service", lambda ctx: service)

    url = "https://sehuatang.org/forum.php?mod=viewthread&tid=1001&page=1"
    _html, meta = await plugin._fetch_html(
        {"network_user_agent": "Mozilla/5.0 Test"},
        url,
    )

    assert meta["fetcher"] == "web_access"
    assert meta["chain"] == "web_access"
    assert meta["wait_target"] == "span#thread_subject"
    assert service.requests[0].purpose == "detail"
    assert service.requests[0].wait_selector == "span#thread_subject"


@pytest.mark.asyncio
async def test_sehuatang_failed_detail_assessment_records_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakePageService(_read("thread_detail_login_wall.html"))
    plugin = SehuatangPlugin({"sehuatang_domain": "https://sehuatang.org", "sehuatang_section_map": {"国产原创": 2}})
    monkeypatch.setattr(sehuatang_module, "get_or_create_page_service", lambda ctx: service)

    ctx: dict[str, object] = {}
    with pytest.raises(RuntimeError):
        await plugin.fetch_detail(
            ctx,
            Candidate(external_id="1001", detail_url="https://sehuatang.org/forum.php?mod=viewthread&tid=1001", meta={}),
        )

    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert len(attempts) == 1
    assert attempts[0].step == "detail"
    assert attempts[0].html_len > 0
    assert attempts[0].magnet_count == 0
    assert attempts[0].success is False
    assert attempts[0].page_state == "login_wall"
