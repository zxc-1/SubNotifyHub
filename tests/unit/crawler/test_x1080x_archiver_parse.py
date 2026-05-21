from __future__ import annotations

import asyncio

from crawler.models.types import Candidate
from crawler.plugins.x1080x import X1080xPlugin


def test_x1080x_archiver_magnet_and_cover() -> None:
    base_url = "https://agaghhh.cc"
    plugin = X1080xPlugin({"x1080x_base_url": base_url, "x1080x_fid": 244, "x1080x_page_limit": 1})

    list_url = f"{base_url}/forum.php?mod=forumdisplay&fid=244&archiver=1&page=1"
    tid = "1014015"
    detail_url = f"{base_url}/forum.php?mod=viewthread&tid={tid}"
    archiver_url = f"{base_url}/forum.php?archiver=1&mod=viewthread&tid={tid}"

    magnet = "magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678&dn=demo"
    cover = "https://img.example/cover.jpg"

    list_html = f"<html><body><a class='s xst' href='forum.php?mod=viewthread&tid={tid}'>测试标题</a></body></html>"
    archiver_html = f"<html><head><title>测试标题</title></head><body>发表于 2026-03-14 12:00 [img]{cover}[/img] {magnet}</body></html>"
    normal_html = "<html><body>no magnet</body></html>"

    async def fake_fetch_html_with_meta(ctx: dict, url: str, *, referer: str | None = None):  # type: ignore[no-untyped-def]
        if url == list_url:
            return list_html, {}
        if url == archiver_url:
            return archiver_html, {}
        if url == detail_url:
            return normal_html, {}
        raise AssertionError(f"unexpected url: {url}, referer={referer}")

    plugin._fetch_html_with_meta = fake_fetch_html_with_meta  # type: ignore[assignment]

    cands = asyncio.run(plugin.discover({}))
    assert len(cands) == 1
    assert cands[0].external_id == tid

    item = asyncio.run(plugin.fetch_detail({}, cands[0]))
    assert item.magnet == magnet
    assert item.cover_url == cover
    assert item.publish_date == "2026-03-14"
    assert item.raw.get("archiver_url") == archiver_url


def test_x1080x_fallback_to_normal_detail() -> None:
    base_url = "https://agaghhh.cc"
    plugin = X1080xPlugin({"x1080x_base_url": base_url, "x1080x_fid": 244, "x1080x_page_limit": 1})

    tid = "20260001"
    detail_url = f"{base_url}/forum.php?mod=viewthread&tid={tid}"
    archiver_url = f"{base_url}/forum.php?archiver=1&mod=viewthread&tid={tid}"

    magnet = "magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa&dn=fallback"

    async def fake_fetch_html_with_meta(ctx: dict, url: str, *, referer: str | None = None):  # type: ignore[no-untyped-def]
        if url == archiver_url:
            return "<html><body>no magnet</body></html>", {}
        if url == detail_url:
            return f"<html><body>{magnet}</body></html>", {}
        raise AssertionError(f"unexpected url: {url}, referer={referer}")

    plugin._fetch_html_with_meta = fake_fetch_html_with_meta  # type: ignore[assignment]

    item = asyncio.run(plugin.fetch_detail({}, Candidate(external_id=tid, detail_url=detail_url, meta={})))

    assert item.magnet == magnet
