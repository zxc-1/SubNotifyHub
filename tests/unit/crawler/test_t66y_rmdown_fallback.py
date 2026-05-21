from __future__ import annotations

import asyncio

import pytest

from crawler.models.types import Candidate
from crawler.plugins import t66y as t66y_module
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


def test_t66y_discover_raises_when_all_list_attempts_are_blocked() -> None:
    plugin = T66yPlugin({})

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        del referer
        plugin._last_fetch_meta = {
            "fetcher": "web_access",
            "chain": "web_access",
            "success": False,
            "blocker": "transport_error",
            "signals": ["persistent profile locked"],
            "final_url": url,
            "status": None,
        }
        return ""

    plugin._get_html = fake_get_html  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="transport_error"):
        asyncio.run(plugin._discover_direct("2026-03-14"))


def test_t66y_discover_raises_when_all_list_attempts_are_unknown_non_success() -> None:
    plugin = T66yPlugin({})

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        del referer
        plugin._last_fetch_meta = {
            "fetcher": "web_access",
            "chain": "web_access",
            "success": False,
            "blocker": "unknown",
            "page_state": "unknown",
            "signals": ["no_positive_signal"],
            "final_url": url,
            "status": 200,
        }
        return "<html><body><div id='root'></div></body></html>"

    plugin._get_html = fake_get_html  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="unknown"):
        asyncio.run(plugin._discover_direct("2026-03-14"))


def test_t66y_discover_raises_when_plain_list_is_empty_but_all_fid_lists_are_blocked() -> None:
    plugin = T66yPlugin({})

    list_plain = "https://t66y.com/thread0806.php"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        del referer
        if url == list_plain:
            plugin._last_fetch_meta = {
                "fetcher": "web_access",
                "chain": "web_access",
                "success": True,
                "blocker": "success",
                "page_state": "success",
                "final_url": url,
                "status": 200,
            }
            return "<html><body><div class='tr3 t_one'>empty index</div></body></html>"
        plugin._last_fetch_meta = {
            "fetcher": "web_access",
            "chain": "web_access",
            "success": False,
            "blocker": "transport_error",
            "page_state": "transport_error",
            "signals": ["persistent profile locked"],
            "final_url": url,
            "status": None,
        }
        return ""

    plugin._get_html = fake_get_html  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="transport_error"):
        asyncio.run(plugin._discover_direct("2026-03-14"))


def test_t66y_discover_raises_when_fixed_blocker_metadata_conflicts_with_readable_entries() -> None:
    plugin = T66yPlugin({})

    list_url = "https://t66y.com/thread0806.php"
    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        del referer
        plugin._last_fetch_meta = {
            "fetcher": "web_access",
            "chain": "web_access",
            "success": False,
            "blocker": "circuit_open",
            "page_state": "circuit_open",
            "signals": ["circuit_open"],
            "final_url": url,
            "status": None,
        }
        if url == list_url:
            return (
                "<html><body><table>"
                f"<tr class='tr3'><td class='tal'><h3><a href='{detail_url}'>帖子标题</a></h3></td>"
                "<td><a class='f10'> 03-14 21:03 </a></td></tr>"
                "</table></body></html>"
            )
        raise AssertionError(url)

    plugin._get_html = fake_get_html  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="circuit_open"):
        asyncio.run(plugin._discover_from_list(list_url, ""))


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


def test_t66y_fetch_detail_resolves_rmdown_magnet(monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = T66yPlugin({})

    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"
    rmdown_link = "http://rmdown.com/link.php?hash=261259214e38a3391fb4a56881648780d01bafd369b"
    ref = "261259214e38a3391fb4a56881648780d01bafd369b"
    reff = "5e9780f9|7763d5be|97072592"
    magnet = "magnet:?xt=urn:btih:259214e38a3391fb4a56881648780d01bafd369b&dn=demo"
    asset_calls: list[dict[str, object]] = []

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        if url == detail_url:
            return f"<html><head><title>测试帖子</title></head><body>{rmdown_link}</body></html>"
        if url == rmdown_link:
            return (
                f'<html><body><input type="hidden" name="reff" id="reff" value="{reff}"><input type="hidden" name="ref" id="ref" value="{ref}"></body></html>'
            )
        if url.startswith("https://rmdown.com/download.php?action=magnet&ref="):
            raise AssertionError("rmdown magnet download must use AssetService")
        raise AssertionError(f"unexpected url: {url}, referer={referer}")

    async def fake_fetch_asset_bytes(ctx, **kwargs):  # type: ignore[no-untyped-def]
        del ctx
        asset_calls.append(dict(kwargs))
        return magnet.encode("utf-8"), {
            "fetcher": "web_access_asset",
            "chain": "web_access_asset",
            "success": True,
            "blocker": "success",
            "status": 200,
            "session_key": kwargs.get("session_key"),
            "final_url": kwargs.get("url"),
        }

    plugin._get_html = fake_get_html  # type: ignore[assignment]
    monkeypatch.setattr(t66y_module, "fetch_asset_bytes", fake_fetch_asset_bytes, raising=False)

    item = asyncio.run(
        plugin.fetch_detail(
            {},
            Candidate(
                external_id="7178150",
                detail_url=detail_url,
                meta={"title": "测试帖子", "publish_date": "2026-03-14", "fetch_url": detail_url, "section": "高清中文字幕"},
            ),
        )
    )

    assert item.title == "测试帖子"
    assert item.external_id == "7178150"
    assert item.magnet == magnet
    assert item.section == "高清中文字幕"
    assert item.raw.get("fetch_url") == detail_url
    assert asset_calls and asset_calls[0]["purpose"] == "rmdown_magnet"


@pytest.mark.asyncio
async def test_t66y_rmdown_magnet_download_uses_web_access_asset_session(monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = T66yPlugin({})

    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"
    rmdown_link = "https://www.rmdown.com/link.php?hash=261259214e38a3391fb4a56881648780d01bafd369b"
    ref = "261259214e38a3391fb4a56881648780d01bafd369b"
    reff = "5e9780f9|7763d5be|97072592"
    magnet = "magnet:?xt=urn:btih:259214e38a3391fb4a56881648780d01bafd369b&dn=asset-session"
    asset_calls: list[dict[str, object]] = []

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        if url == detail_url:
            plugin._last_fetch_meta = {"success": True, "blocker": "success", "status": 200, "final_url": url}
            return f"<html><head><title>测试帖子</title></head><body>{rmdown_link}</body></html>"
        if url == rmdown_link:
            plugin._last_fetch_meta = {
                "success": True,
                "blocker": "success",
                "status": 200,
                "final_url": url,
                "session_key": "t66y:www.rmdown.com",
            }
            return (
                f'<html><body><input type="hidden" name="reff" id="reff" value="{reff}"><input type="hidden" name="ref" id="ref" value="{ref}"></body></html>'
            )
        if url.startswith("https://rmdown.com/download.php?action=magnet&ref="):
            raise AssertionError("rmdown magnet download must use AssetService, not PageService HTML fetch")
        raise AssertionError(f"unexpected url: {url}, referer={referer}")

    async def fake_fetch_asset_bytes(ctx, **kwargs):  # type: ignore[no-untyped-def]
        del ctx
        asset_calls.append(dict(kwargs))
        return magnet.encode("utf-8"), {
            "fetcher": "web_access_asset",
            "chain": "web_access_asset",
            "success": True,
            "blocker": "success",
            "status": 200,
            "session_key": kwargs.get("session_key"),
            "final_url": kwargs.get("url"),
        }

    plugin._get_html = fake_get_html  # type: ignore[assignment]
    monkeypatch.setattr(t66y_module, "fetch_asset_bytes", fake_fetch_asset_bytes, raising=False)

    ctx: dict[str, object] = {}
    item = await plugin.fetch_detail(
        ctx,
        Candidate(
            external_id="7178150",
            detail_url=detail_url,
            meta={"title": "测试帖子", "publish_date": "2026-03-14", "fetch_url": detail_url, "section": "高清中文字幕"},
        ),
    )

    assert item.magnet == magnet
    assert len(asset_calls) == 1
    call = asset_calls[0]
    assert call["source"] == "t66y"
    assert call["purpose"] == "rmdown_magnet"
    assert call["referer"] == rmdown_link
    assert call["session_key"] == "t66y:www.rmdown.com"
    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert [trace.step for trace in attempts] == ["detail", "rmdown_page", "rmdown_magnet"]
    assert attempts[-1].fetch_meta.get("fetcher") == "web_access_asset"


def test_t66y_fetch_detail_does_not_raise_on_stale_failure_reasons_when_page_is_readable() -> None:
    plugin = T66yPlugin({})

    detail_url = "https://t66y.com/htm_data/2605/2/7262070.html"
    magnet = "magnet:?xt=urn:btih:1a45503f8e1b36d9b95fbc452bedb002303aa795&dn=demo"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        del referer
        plugin._last_fetch_meta = {
            "success": True,
            "blocker": "success",
            "page_state": "success",
            "failure_reasons_in_chain": ["circuit_open", "circuit_open"],
            "status": None,
            "final_url": url,
        }
        return f"<html><body><div class='tpc_content'>{magnet}</div></body></html>"

    plugin._get_html = fake_get_html  # type: ignore[assignment]

    item = asyncio.run(plugin.fetch_detail({}, Candidate(external_id="7262070", detail_url=detail_url, meta={"title": "测试帖子"})))

    assert item.magnet == magnet


def test_t66y_fetch_detail_extracts_section_summary_content_and_cover() -> None:
    plugin = T66yPlugin({})

    detail_url = "https://t66y.com/htm_data/2605/2/7261931.html"
    magnet = "magnet:?xt=urn:btih:5041c58b3a5bcf1f0bf39225634fb1baedb9d80&dn=demo"
    img1 = "https://i222.ttimg.net/img/6666/1764394047.fst.yV5.jpg"
    img2 = "https://i222.ttimg.net/img/6666/1764393828.fst.kw3.jpg"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        del referer
        plugin._last_fetch_meta = {
            "success": True,
            "blocker": "success",
            "page_state": "success",
            "status": 200,
            "final_url": url,
        }
        return (
            "<html><body>"
            "<div class='tpc_content do_not_catch' id='conttpc'>"
            "【影片名稱】：FC2 4803269【限定】【ブラックフライデーSALE】年に一度の素人豊漁祭！第2弾！<br>"
            "【影片格式】：MP4<br>"
            "【影片大小】：1.38G<br>"
            "【影片時間】：00:35:26<br>"
            "大学卒業を目前に控えた彼女は、最後の思い出作りとしてカメラの前に立つ。<br>"
            "緊張しながらも次第に快感に溺れていく姿が生々しく映し出される。"
            f"<br><img ess-data='{img1}' src='{img1}'><br><img ess-data='{img2}' src='{img2}'>"
            f"<br>{magnet}"
            "</div></body></html>"
        )

    plugin._get_html = fake_get_html  # type: ignore[assignment]

    item = asyncio.run(
        plugin.fetch_detail(
            {},
            Candidate(
                external_id="7261931",
                detail_url=detail_url,
                meta={
                    "title": "FC2 4803269【限定】【ブラックフライデーSALE】年に一度の素人豊漁祭！第2弾！",
                    "publish_date": "2026-05-16",
                    "section": "高清中文字幕",
                },
            ),
        )
    )

    assert item.section == "高清中文字幕"
    assert item.summary.startswith("大学卒業を目前に控えた彼女は")
    assert "【影片格式】：MP4" in item.content
    assert item.cover_url == img1
    assert item.preview_urls == [img2]


def test_t66y_fetch_detail_raises_access_blocker_before_missing_magnet() -> None:
    plugin = T66yPlugin({})

    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        del referer
        plugin._last_fetch_meta = {
            "success": False,
            "blocker": "circuit_open",
            "page_state": "circuit_open",
            "status": None,
            "final_url": url,
            "signals": ["challenge", "circuit_open"],
        }
        return ""

    plugin._get_html = fake_get_html  # type: ignore[assignment]
    ctx: dict[str, object] = {}

    with pytest.raises(RuntimeError, match="circuit_open"):
        asyncio.run(plugin.fetch_detail(ctx, Candidate(external_id="7178150", detail_url=detail_url, meta={"title": "测试帖子"})))

    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert [trace.step for trace in attempts] == ["detail"]
    assert attempts[0].page_state == "circuit_open"


def test_t66y_fetch_detail_raises_missing_magnet_when_detail_and_rmdown_are_readable_but_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = T66yPlugin({})

    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"
    rmdown_link = "http://rmdown.com/link.php?hash=261259214e38a3391fb4a56881648780d01bafd369b"
    ref = "261259214e38a3391fb4a56881648780d01bafd369b"
    reff = "5e9780f9|7763d5be|97072592"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        del referer
        plugin._last_fetch_meta = {"success": True, "blocker": "success", "status": 200, "final_url": url}
        if url == detail_url:
            return f"<html><body><div id='read_tpc'><a href='{rmdown_link}'>rmdown</a></div></body></html>"
        if url == rmdown_link:
            return f'<html><body><input id="reff" value="{reff}"><input id="ref" value="{ref}"></body></html>'
        if url.startswith("https://rmdown.com/download.php?action=magnet&ref="):
            raise AssertionError("rmdown magnet download must use AssetService")
        raise AssertionError(f"unexpected url: {url}")

    async def fake_fetch_asset_bytes(ctx, **kwargs):  # type: ignore[no-untyped-def]
        del ctx, kwargs
        return b"<html><body>no magnet here</body></html>", {
            "fetcher": "web_access_asset",
            "chain": "web_access_asset",
            "success": True,
            "blocker": "success",
            "status": 200,
        }

    plugin._get_html = fake_get_html  # type: ignore[assignment]
    monkeypatch.setattr(t66y_module, "fetch_asset_bytes", fake_fetch_asset_bytes, raising=False)

    with pytest.raises(RuntimeError, match="未解析到 magnet"):
        asyncio.run(plugin.fetch_detail({}, Candidate(external_id="7178150", detail_url=detail_url, meta={"title": "测试帖子"})))


def test_t66y_fetch_detail_raises_access_blocker_when_rmdown_page_is_nonempty_login_wall() -> None:
    plugin = T66yPlugin({})

    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"
    rmdown_link = "http://rmdown.com/link.php?hash=261259214e38a3391fb4a56881648780d01bafd369b"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        del referer
        if url == detail_url:
            plugin._last_fetch_meta = {"success": True, "blocker": "success", "status": 200, "final_url": url}
            return f"<html><body><div id='read_tpc'><a href='{rmdown_link}'>rmdown</a></div></body></html>"
        if url == rmdown_link:
            plugin._last_fetch_meta = {
                "success": False,
                "blocker": "login",
                "page_state": "login",
                "status": 200,
                "final_url": url,
                "signals": ["please login"],
            }
            return "<html><body>please login first</body></html>"
        raise AssertionError(url)

    plugin._get_html = fake_get_html  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="login"):
        asyncio.run(plugin.fetch_detail({}, Candidate(external_id="7178150", detail_url=detail_url, meta={"title": "测试帖子"})))


def test_t66y_fetch_detail_raises_access_blocker_when_rmdown_magnet_is_nonempty_challenge_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = T66yPlugin({})

    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"
    rmdown_link = "http://rmdown.com/link.php?hash=261259214e38a3391fb4a56881648780d01bafd369b"
    ref = "261259214e38a3391fb4a56881648780d01bafd369b"
    reff = "5e9780f9|7763d5be|97072592"

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        del referer
        if url == detail_url:
            plugin._last_fetch_meta = {"success": True, "blocker": "success", "status": 200, "final_url": url}
            return f"<html><body><div id='read_tpc'><a href='{rmdown_link}'>rmdown</a></div></body></html>"
        if url == rmdown_link:
            plugin._last_fetch_meta = {"success": True, "blocker": "success", "status": 200, "final_url": url}
            return f'<html><body><input id="reff" value="{reff}"><input id="ref" value="{ref}"></body></html>'
        if url.startswith("https://rmdown.com/download.php?action=magnet&ref="):
            raise AssertionError("rmdown magnet download must use AssetService")
        raise AssertionError(url)

    async def fake_fetch_asset_bytes(ctx, **kwargs):  # type: ignore[no-untyped-def]
        del ctx
        return b"<html><body>Just a moment...</body></html>", {
            "fetcher": "web_access_asset",
            "chain": "web_access_asset",
            "success": False,
            "blocker": "challenge",
            "page_state": "challenge",
            "status": 503,
            "final_url": kwargs.get("url"),
            "signals": ["cloudflare challenge"],
        }

    plugin._get_html = fake_get_html  # type: ignore[assignment]
    monkeypatch.setattr(t66y_module, "fetch_asset_bytes", fake_fetch_asset_bytes, raising=False)

    with pytest.raises(RuntimeError, match="challenge"):
        asyncio.run(plugin.fetch_detail({}, Candidate(external_id="7178150", detail_url=detail_url, meta={"title": "测试帖子"})))


def test_t66y_fetch_detail_records_detail_rmdown_and_magnet_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = T66yPlugin({})
    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"
    rmdown_link = "http://rmdown.com/link.php?hash=261259214e38a3391fb4a56881648780d01bafd369b"
    ref = "261259214e38a3391fb4a56881648780d01bafd369b"
    reff = "5e9780f9|7763d5be|97072592"
    magnet = "magnet:?xt=urn:btih:259214e38a3391fb4a56881648780d01bafd369b&dn=demo"
    asset_calls: list[dict[str, object]] = []

    async def fake_get_html(url: str, *, referer: str | None = None) -> str:
        plugin._last_fetch_meta = {"success": True, "blocker": "success", "status": 200, "final_url": url}
        if url == detail_url:
            return f"<html><body>{rmdown_link}</body></html>"
        if url == rmdown_link:
            return f'<html><body><input id="reff" value="{reff}"><input id="ref" value="{ref}"></body></html>'
        if url.startswith("https://rmdown.com/download.php?action=magnet&ref="):
            raise AssertionError("rmdown magnet download must use AssetService")
        raise AssertionError(url)

    async def fake_fetch_asset_bytes(ctx, **kwargs):  # type: ignore[no-untyped-def]
        del ctx
        asset_calls.append(dict(kwargs))
        return magnet.encode("utf-8"), {
            "fetcher": "web_access_asset",
            "chain": "web_access_asset",
            "success": True,
            "blocker": "success",
            "status": 200,
            "session_key": kwargs.get("session_key"),
            "final_url": kwargs.get("url"),
        }

    plugin._get_html = fake_get_html  # type: ignore[assignment]
    monkeypatch.setattr(t66y_module, "fetch_asset_bytes", fake_fetch_asset_bytes, raising=False)
    ctx: dict[str, object] = {}
    item = asyncio.run(plugin.fetch_detail(ctx, Candidate(external_id="7178150", detail_url=detail_url, meta={"title": "测试帖子"})))

    assert item.magnet == magnet
    assert asset_calls and asset_calls[0]["purpose"] == "rmdown_magnet"
    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert [trace.step for trace in attempts] == ["detail", "rmdown_page", "rmdown_magnet"]
    assert attempts[-1].magnet_count == 1
