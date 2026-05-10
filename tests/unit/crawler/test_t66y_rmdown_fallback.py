from __future__ import annotations

import asyncio

from crawler.models.types import Candidate
from crawler.plugins.t66y import T66yPlugin


def test_t66y_discover_falls_back_to_fid_and_queues_detail_without_prefilled_magnet() -> None:
    plugin = T66yPlugin({})

    list_plain = "https://t66y.com/thread0806.php"
    list_fid2 = "https://t66y.com/thread0806.php?fid=2"
    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"
    rmdown_link = "http://rmdown.com/link.php?hash=261259214e38a3391fb4a56881648780d01bafd369b"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        if url == list_plain:
            # no valid thread links
            return "<html><body><a href='/login.php'>登录</a></body></html>"
        if url == list_fid2:
            return (
                "<html><body><table>"
                f"<tr class='tr3'><td class='tal'><h3><a href='{detail_url}'>帖子标题</a></h3></td>"
                "<td><a class='f10'> 03-14 21:03 </a></td></tr>"
                "</table></body></html>"
            )
        if url == detail_url or url == rmdown_link or url.startswith("https://rmdown.com/download.php?action=magnet&ref="):
            raise AssertionError("discover should not pre-resolve detail/rmdown magnet")
        raise AssertionError(f"unexpected url: {url}, referer={referer}")

    plugin._get_html = fake_get_html  # type: ignore[assignment]

    cands = asyncio.run(plugin._discover_direct("2026-03-14"))

    assert len(cands) == 1
    assert cands[0].external_id == "7178150"
    assert cands[0].detail_url == detail_url
    assert cands[0].meta.get("title") == "帖子标题"
    assert "magnet" not in cands[0].meta
    assert cands[0].meta.get("source_tid") == "7178150"
    assert cands[0].meta.get("raw") == {"url": detail_url, "external_id_original": detail_url}


def test_t66y_discover_filters_by_date() -> None:
    plugin = T66yPlugin({})

    list_url = "https://t66y.com/thread0806.php?fid=2"
    detail_new = "https://t66y.com/htm_data/2603/2/1111111.html"
    detail_old = "https://t66y.com/htm_data/2603/2/2222222.html"
    magnet_new = "magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678&dn=new"

    list_html = (
        "<html><body><table>"
        f"<tr class='tr3'><td class='tal'><h3><a href='{detail_new}'>新帖</a></h3></td>"
        "<td><a class='f10'> 03-14 21:03 </a></td></tr>"
        f"<tr class='tr3'><td class='tal'><h3><a href='{detail_old}'>旧帖</a></h3></td>"
        "<td><a class='f10'> 03-13 21:03 </a></td></tr>"
        "</table></body></html>"
    )

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        if url == list_url:
            return list_html
        if url == detail_new:
            return f"<html><body>{magnet_new}</body></html>"
        if url == detail_old:
            raise AssertionError("should not fetch old detail when filtering by date")
        raise AssertionError(f"unexpected url: {url}, referer={referer}")

    plugin._get_html = fake_get_html  # type: ignore[assignment]

    cands = asyncio.run(plugin._discover_from_list(list_url, "2026-03-14"))

    assert len(cands) == 1
    assert cands[0].external_id == "1111111"
    assert cands[0].detail_url == detail_new


def test_t66y_fetch_detail_resolves_rmdown_magnet() -> None:
    plugin = T66yPlugin({})

    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"
    rmdown_link = "http://rmdown.com/link.php?hash=261259214e38a3391fb4a56881648780d01bafd369b"
    ref = "261259214e38a3391fb4a56881648780d01bafd369b"
    reff = "5e9780f9|7763d5be|97072592"
    magnet = "magnet:?xt=urn:btih:259214e38a3391fb4a56881648780d01bafd369b&dn=demo"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        if url == detail_url:
            return f"<html><head><title>测试帖子</title></head><body>{rmdown_link}</body></html>"
        if url == rmdown_link:
            return (
                f'<html><body><input type="hidden" name="reff" id="reff" value="{reff}"><input type="hidden" name="ref" id="ref" value="{ref}"></body></html>'
            )
        if url.startswith("https://rmdown.com/download.php?action=magnet&ref="):
            return magnet
        raise AssertionError(f"unexpected url: {url}, referer={referer}")

    plugin._get_html = fake_get_html  # type: ignore[assignment]

    item = asyncio.run(
        plugin.fetch_detail(
            {},
            Candidate(
                external_id="7178150",
                detail_url=detail_url,
                meta={"title": "测试帖子", "publish_date": "2026-03-14", "fetch_url": detail_url},
            ),
        )
    )

    assert item.title == "测试帖子"
    assert item.external_id == "7178150"
    assert item.magnet == magnet
    assert item.raw.get("fetch_url") == detail_url


def test_t66y_fetch_detail_records_detail_rmdown_and_magnet_steps() -> None:
    plugin = T66yPlugin({})
    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"
    rmdown_link = "http://rmdown.com/link.php?hash=261259214e38a3391fb4a56881648780d01bafd369b"
    ref = "261259214e38a3391fb4a56881648780d01bafd369b"
    reff = "5e9780f9|7763d5be|97072592"
    magnet = "magnet:?xt=urn:btih:259214e38a3391fb4a56881648780d01bafd369b&dn=demo"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        plugin._last_fetch_meta = {"success": True, "blocker": "success", "status": 200, "final_url": url}
        if url == detail_url:
            return f"<html><body>{rmdown_link}</body></html>"
        if url == rmdown_link:
            return f'<html><body><input id="reff" value="{reff}"><input id="ref" value="{ref}"></body></html>'
        if url.startswith("https://rmdown.com/download.php?action=magnet&ref="):
            return magnet
        raise AssertionError(url)

    plugin._get_html = fake_get_html  # type: ignore[assignment]
    ctx: dict[str, object] = {}
    item = asyncio.run(plugin.fetch_detail(ctx, Candidate(external_id="7178150", detail_url=detail_url, meta={"title": "测试帖子"})))

    assert item.magnet == magnet
    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert [trace.step for trace in attempts] == ["detail", "rmdown_page", "rmdown_magnet"]
    assert attempts[-1].magnet_count == 1
