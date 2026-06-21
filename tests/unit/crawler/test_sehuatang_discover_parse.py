from __future__ import annotations

from pathlib import Path

import pytest

from crawler.plugins import sehuatang as sehuatang_module
from crawler.plugins.sehuatang import SehuatangPlugin
from web_access.detectors import Detector
from web_access.models import PageSnapshot

_FIXTURES = Path(__file__).parent / "fixtures" / "sehuatang"


def _read(name: str) -> str:
    return (_FIXTURES / name).read_text(encoding="utf-8")


def _ctx(*, page_limit: int = 1) -> dict[str, object]:
    return {
        "sehuatang_domain": "https://sehuatang.org",
        "sehuatang_section_map": {"国产原创": 2},
        "sehuatang_page_limit": page_limit,
        "sehuatang_discover_mode": "stop_tid",
        "params": {"section": "国产原创", "page_limit": page_limit},
    }


def test_sehuatang_plugin_ignores_malformed_page_limit_context_value() -> None:
    ctx = _ctx()
    ctx["sehuatang_page_limit"] = "oops"

    plugin = SehuatangPlugin(ctx)

    assert plugin.page_limit == 9


@pytest.mark.asyncio
async def test_discover_parses_pc_list_rows_into_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = SehuatangPlugin(_ctx())

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("forum_list_ok.html"), {
            "fetcher": "http",
            "chain": "http",
            "fallback": False,
            "fallback_reason": "",
            "challenge_seen": False,
            "final_url": url,
            "status": 200,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    candidates = await plugin.discover(_ctx())
    assert [cand.external_id for cand in candidates] == ["1001", "1002"]
    assert candidates[0].detail_url == "https://sehuatang.org/forum.php?mod=viewthread&tid=1001&page=1"
    assert candidates[0].meta["publish_date"] == "2026-03-10"
    assert candidates[1].detail_url == "https://sehuatang.org/thread-1002-1-1.html"


@pytest.mark.asyncio
async def test_discover_parses_mobile_list_when_pc_rows_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = SehuatangPlugin(_ctx())

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("forum_list_mobile_only.html"), {
            "fetcher": "browser",
            "chain": "http->fs->browser",
            "fallback": True,
            "fallback_reason": "challenge|error:fs",
            "challenge_seen": False,
            "final_url": url + "&mobile=2",
            "status": 200,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    candidates = await plugin.discover(_ctx())
    assert [cand.external_id for cand in candidates] == ["2001", "2002"]
    assert candidates[0].meta["page_kind"] == "mobile_list"
    assert candidates[0].meta["publish_date"] == "2026-03-09"


@pytest.mark.asyncio
async def test_discover_continues_when_web_access_wait_selector_miss_still_has_mobile_list_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = SehuatangPlugin(_ctx())
    detector = Detector()
    mobile_html = _read("forum_list_mobile_only.html")

    class FakePageService:
        async def open(self, request):
            snapshot = PageSnapshot(
                ok=False,
                url=request.url,
                final_url=f"{request.url}&mobile=2",
                mode="stealth",
                status=200,
                html=mobile_html,
                text="移动版帖子一 2026-03-09 移动版帖子二 2026-03-08",
                title="色花堂 - 手机版列表",
                metadata={
                    "selector_found": False,
                    "selector_wait_attempted": True,
                },
                errors=[],
            )
            snapshot.page_state = detector.classify(snapshot, request)
            snapshot.ok = snapshot.page_state == "success"
            return snapshot

    monkeypatch.setattr(sehuatang_module, "get_or_create_page_service", lambda ctx: FakePageService())

    candidates = await plugin.discover(_ctx())

    assert [cand.external_id for cand in candidates] == ["2001", "2002"]
    assert candidates[0].meta["page_kind"] == "mobile_list"
    assert candidates[0].meta["fetch_meta"]["blocker"] == "success"
    assert candidates[0].meta["fetch_meta"]["wait_target"] == "tbody[id^='normalthread_']"
    assert candidates[0].meta["fetch_meta"]["final_url"].endswith("&mobile=2")


@pytest.mark.asyncio
async def test_discover_raises_access_blocker_for_login_wall(monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = SehuatangPlugin(_ctx())

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("forum_list_login_wall.html"), {
            "fetcher": "browser",
            "chain": "http->browser",
            "fallback": True,
            "fallback_reason": "challenge_final",
            "challenge_seen": False,
            "success": False,
            "blocker": "login_wall",
            "final_url": url,
            "status": 200,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    with pytest.raises(RuntimeError, match="login_wall"):
        await plugin.discover(_ctx(page_limit=2))


@pytest.mark.asyncio
async def test_discover_raises_access_blocker_for_transport_error(monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = SehuatangPlugin(_ctx())

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return "", {
            "fetcher": "web_access",
            "chain": "web_access",
            "fallback": False,
            "fallback_reason": "transport_error",
            "challenge_seen": False,
            "success": False,
            "blocker": "transport_error",
            "final_url": url,
            "status": None,
            "signals": ["persistent profile locked"],
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    with pytest.raises(RuntimeError, match="transport_error"):
        await plugin.discover(_ctx())


@pytest.mark.asyncio
async def test_discover_raises_access_blocker_for_partial_render(monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = SehuatangPlugin(_ctx())

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return "<html><body><div id='app'>loading</div></body></html>", {
            "fetcher": "web_access",
            "chain": "web_access",
            "fallback": False,
            "fallback_reason": "partial_render",
            "challenge_seen": False,
            "success": False,
            "blocker": "partial_render",
            "page_state": "partial_render",
            "final_url": url,
            "status": 200,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    with pytest.raises(RuntimeError, match="partial_render"):
        await plugin.discover(_ctx())


@pytest.mark.asyncio
async def test_discover_raises_when_fixed_blocker_metadata_conflicts_with_readable_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = SehuatangPlugin(_ctx())

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("forum_list_ok.html"), {
            "fetcher": "web_access",
            "chain": "web_access",
            "fallback": False,
            "fallback_reason": "circuit_open",
            "challenge_seen": False,
            "success": False,
            "blocker": "circuit_open",
            "page_state": "circuit_open",
            "final_url": url,
            "status": None,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    with pytest.raises(RuntimeError, match="circuit_open"):
        await plugin.discover(_ctx())


@pytest.mark.asyncio
async def test_discover_keeps_candidates_when_final_snapshot_succeeds_after_challenge_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = SehuatangPlugin(_ctx())

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("forum_list_ok.html"), {
            "fetcher": "web_access",
            "chain": "web_access",
            "fallback": True,
            "fallback_reason": None,
            "challenge_seen": True,
            "success": True,
            "blocker": "success",
            "page_state": "success",
            "failure_reasons_in_chain": ["challenge", "challenge"],
            "final_url": url,
            "status": None,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    candidates = await plugin.discover(_ctx())

    assert [cand.external_id for cand in candidates] == ["1001", "1002"]
    assert candidates[0].meta["fetch_meta"]["blocker"] == "success"
