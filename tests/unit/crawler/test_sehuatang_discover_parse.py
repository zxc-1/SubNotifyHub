from __future__ import annotations

from pathlib import Path

import pytest

from crawler.plugins.sehuatang import SehuatangPlugin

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
async def test_discover_returns_empty_list_for_login_wall(monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = SehuatangPlugin(_ctx())

    async def fake_fetch_html(ctx: dict[str, object], url: str):
        return _read("forum_list_login_wall.html"), {
            "fetcher": "browser",
            "chain": "http->browser",
            "fallback": True,
            "fallback_reason": "challenge_final",
            "challenge_seen": False,
            "final_url": url,
            "status": 200,
        }

    monkeypatch.setattr(plugin, "_fetch_html", fake_fetch_html)

    candidates = await plugin.discover(_ctx(page_limit=2))
    assert candidates == []
