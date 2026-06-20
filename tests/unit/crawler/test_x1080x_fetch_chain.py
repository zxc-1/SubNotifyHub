from __future__ import annotations

import asyncio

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


def test_x1080x_forum_url_prefers_archiver_list_shape_to_reduce_cf() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})

    assert plugin._forum_url(page=1, typeid=5479) == ("https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&archiver=1&page=1&filter=typeid&typeid=5479")


def test_x1080x_plugin_ignores_malformed_numeric_context_values() -> None:
    plugin = X1080xPlugin(
        {
            "x1080x_base_url": "https://agaghhh.cc",
            "x1080x_fid": "oops",
            "x1080x_page_limit": "oops",
            "crawler_min_delay_s": "oops",
            "crawler_max_delay_s": "oops",
            "crawler_burst_every": "oops",
            "crawler_burst_rest_min_s": "oops",
            "crawler_burst_rest_max_s": "oops",
        }
    )

    assert plugin.fid == 244
    assert plugin.page_limit == 9
    assert plugin.limiter.policy.min_delay_s == 1.6
    assert plugin.limiter.policy.max_delay_s == 3.8
    assert plugin.limiter.policy.burst_every == 8
    assert plugin.limiter.policy.burst_rest_range_s == (5.0, 10.0)


def test_x1080x_discover_ignores_malformed_page_limit_before_unknown_section() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})

    cands = asyncio.run(plugin.discover({"section": "不存在", "page_limit": "oops"}))

    assert cands == []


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
@pytest.mark.parametrize(
    ("html", "meta", "expected_blocker"),
    [
        (
            "",
            {
                "success": False,
                "blocker": "circuit_open",
                "page_state": "circuit_open",
                "failure_reasons_in_chain": ["challenge", "circuit_open"],
            },
            "circuit_open",
        ),
        (
            "<html><body>请先登录后继续访问</body></html>",
            {
                "success": False,
                "blocker": "login_wall",
                "page_state": "login_wall",
                "signals": ["login_wall"],
            },
            "login_wall",
        ),
    ],
)
async def test_x1080x_discover_raises_access_blocker_when_list_page_not_parseable(
    html: str,
    meta: dict[str, object],
    expected_blocker: str,
) -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244, "x1080x_page_limit": 1})
    list_url = "https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&archiver=1&page=1&filter=typeid&typeid=5479"

    async def fake_fetch_html_with_meta(ctx: dict, url: str, *, referer: str | None = None):  # type: ignore[no-untyped-def]
        del ctx, referer
        assert url == list_url
        return html, meta

    plugin._fetch_html_with_meta = fake_fetch_html_with_meta  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match=expected_blocker):
        await plugin.discover({"section": "中文字幕", "page_limit": 1})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "list_html",
    [
        (
            "<html><body><table id='threadlisttableid'>"
            "<tbody id='stickthread_148288'><tr><th>"
            "<a class='s xst' href='forum.php?mod=viewthread&tid=148288'>[公告] 防屏蔽</a>"
            "</th></tr></tbody></table></body></html>"
        ),
        (
            "<html><body><div id='threadlist'>"
            "<tbody id='announcement_1'><tr><th>"
            "<a class='s xst' href='forum.php?mod=viewthread&tid=148288'>最新地址</a>"
            "</th></tr></tbody>"
            "<tbody id='separatorline_1'><tr><th>separator</th></tr></tbody>"
            "</div></body></html>"
        ),
    ],
)
async def test_x1080x_discover_does_not_silently_return_zero_candidates_for_notice_only_success_page(list_html: str) -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244, "x1080x_page_limit": 1})
    list_url = "https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&archiver=1&page=1&filter=typeid&typeid=5479"

    async def fake_fetch_html_with_meta(ctx: dict, url: str, *, referer: str | None = None):  # type: ignore[no-untyped-def]
        del ctx, referer
        assert url == list_url
        return list_html, {
            "success": True,
            "blocker": "success",
            "page_state": "success",
            "chain": "web_access",
            "status": 200,
        }

    plugin._fetch_html_with_meta = fake_fetch_html_with_meta  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="selector_miss"):
        await plugin.discover({"section": "中文字幕", "page_limit": 1})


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


@pytest.mark.asyncio
async def test_x1080x_fetch_detail_retries_archive_after_detail_session_success() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    tid = "1032566"
    archive_url = f"https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid={tid}"
    detail_url = f"https://agaghhh.cc/forum.php?mod=viewthread&tid={tid}"
    magnet = "magnet:?xt=urn:btih:abcdefabcdefabcdefabcdefabcdefabcdefabcd&dn=retry"
    calls: list[str] = []

    async def fake_fetch(ctx, url, *, referer=None):  # type: ignore[no-untyped-def]
        del ctx
        calls.append(f"{url}|referer={referer or ''}")
        if url == archive_url and len([call for call in calls if call.startswith(archive_url)]) == 1:
            return "", {"success": False, "blocker": "transport_error", "page_state": "transport_error", "status": None}
        if url == detail_url:
            return (
                "<html><body>"
                "<span id='thread_subject'>CAWD-990 正常详情标题</span>"
                "<td id='postmessage_1' class='t_f'>详情页有正文但没有磁力。</td>"
                "</body></html>",
                {"success": True, "blocker": "success", "status": 200},
            )
        if url == archive_url:
            return (
                f"<html><head><title>CAWD-990 Archiver</title></head><body>下载地址 {magnet}</body></html>",
                {"success": True, "blocker": "success", "status": 200},
            )
        raise AssertionError(url)

    plugin._fetch_html_with_meta = fake_fetch  # type: ignore[assignment]
    ctx: dict[str, object] = {}

    item = await plugin.fetch_detail(ctx, Candidate(external_id=tid, detail_url=detail_url, meta={}))

    assert item.magnet == magnet
    assert calls == [
        f"{archive_url}|referer=https://agaghhh.cc/forum.php",
        f"{detail_url}|referer=https://agaghhh.cc/forum.php",
        f"{archive_url}|referer={detail_url}",
    ]
    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert [trace.step for trace in attempts] == ["archive", "detail", "archive_retry_after_detail"]
    assert attempts[-1].magnet_count == 1


@pytest.mark.asyncio
async def test_x1080x_fetch_detail_prefers_real_detail_title_and_body_over_generic_archiver_title() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    tid = "1031188"
    archive_url = f"https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid={tid}"
    detail_url = f"https://agaghhh.cc/forum.php?mod=viewthread&tid={tid}"
    magnet = "magnet:?xt=urn:btih:abcdefabcdefabcdefabcdefabcdefabcdefabcd&dn=demo"

    async def fake_fetch(ctx, url, *, referer=None):  # type: ignore[no-untyped-def]
        del ctx, referer
        if url == archive_url:
            return (
                f"<html><head><title>x1080x.com's Archiver</title></head><body>[img]https://img.example/cover.jpg[/img]{magnet}</body></html>",
                {"success": True, "blocker": "success", "status": 200},
            )
        if url == detail_url:
            return (
                "<html><body>"
                "<span id='thread_subject'>SSIS-001 真正帖子标题</span>"
                "<td id='postmessage_1' class='t_f'>这是第一段简介。<br/>第二段包含更多详情。</td>"
                "</body></html>",
                {"success": True, "blocker": "success", "status": 200},
            )
        raise AssertionError(url)

    plugin._fetch_html_with_meta = fake_fetch  # type: ignore[assignment]
    ctx: dict[str, object] = {}

    item = await plugin.fetch_detail(ctx, Candidate(external_id=tid, detail_url=detail_url, meta={}))

    assert item.magnet == magnet
    assert item.title == "SSIS-001 真正帖子标题"
    assert "第一段简介" in item.summary
    assert "第二段包含更多详情" in item.content
    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert [trace.step for trace in attempts] == ["archive", "detail"]


@pytest.mark.asyncio
async def test_x1080x_fetch_detail_uses_fetch_meta_title_and_archiver_text_when_detail_is_blocked() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    tid = "1031189"
    archive_url = f"https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid={tid}"
    detail_url = f"https://agaghhh.cc/forum.php?mod=viewthread&tid={tid}"
    magnet = "magnet:?xt=urn:btih:1111111111111111111111111111111111111111&dn=meta-title"

    async def fake_fetch(ctx, url, *, referer=None):  # type: ignore[no-untyped-def]
        del ctx, referer
        if url == archive_url:
            return (
                f"<html><head><title>x1080x.com's Archiver</title></head><body>发表于 2026-05-16 FC2 系列真实简介。<br/>第二段补充信息。{magnet}</body></html>",
                {
                    "success": True,
                    "blocker": "success",
                    "status": 200,
                    "challenge_title_before": "x1080x.com's Archiver",
                    "challenge_title_after": "FC2-PPV-1234567 系列真实标题",
                },
            )
        if url == detail_url:
            return "", {
                "success": False,
                "blocker": "circuit_open",
                "page_state": "circuit_open",
                "failure_reasons_in_chain": ["challenge", "circuit_open"],
            }
        raise AssertionError(url)

    plugin._fetch_html_with_meta = fake_fetch  # type: ignore[assignment]

    item = await plugin.fetch_detail({}, Candidate(external_id=tid, detail_url=detail_url, meta={}))

    assert item.magnet == magnet
    assert item.title == "FC2-PPV-1234567 系列真实标题"
    assert "FC2 系列真实简介" in item.summary
    assert "第二段补充信息" in item.content


@pytest.mark.asyncio
async def test_x1080x_fetch_detail_strips_archiver_title_suffix_and_skips_forum_breadcrumb_summary() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    tid = "1032299"
    archive_url = f"https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid={tid}"
    detail_url = f"https://agaghhh.cc/forum.php?mod=viewthread&tid={tid}"
    magnet = "magnet:?xt=urn:btih:2222222222222222222222222222222222222222&dn=clean-title"

    async def fake_fetch(ctx, url, *, referer=None):  # type: ignore[no-untyped-def]
        del ctx, referer
        if url == archive_url:
            return (
                "<html><head><title>"
                "MIDA-619 [中文字幕](HD1080P) 示例标题 - BT综合区论坛 - Powered by Discuz! Archiver"
                "</title></head><body>"
                "论坛 › BT综合区 › MIDA-619 [中文字幕](HD1080P) 示例标题<br/>"
                "发片员<br/>"
                "MIDA-619 [中文字幕](HD1080P) 示例标题<br/>"
                "配信開始日：2026-04-30<br/>"
                "商品発売日：2026-05-04<br/>"
                "収録時間：150分<br/>"
                f"{magnet}"
                "</body></html>",
                {"success": True, "blocker": "success", "status": 200},
            )
        if url == detail_url:
            return "", {
                "success": False,
                "blocker": "circuit_open",
                "page_state": "circuit_open",
            }
        raise AssertionError(url)

    plugin._fetch_html_with_meta = fake_fetch  # type: ignore[assignment]

    item = await plugin.fetch_detail({}, Candidate(external_id=tid, detail_url=detail_url, meta={}))

    assert item.title == "MIDA-619 [中文字幕](HD1080P) 示例标题"
    assert item.summary == "配信開始日：2026-04-30 商品発売日：2026-05-04"
    assert "论坛" not in item.summary
    assert "Archiver" not in item.title


@pytest.mark.asyncio
async def test_x1080x_fetch_detail_strips_leading_chevron_title_line_from_summary() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    tid = "1032300"
    archive_url = f"https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid={tid}"
    detail_url = f"https://agaghhh.cc/forum.php?mod=viewthread&tid={tid}"
    magnet = "magnet:?xt=urn:btih:3333333333333333333333333333333333333333&dn=clean-summary"

    async def fake_fetch(ctx, url, *, referer=None):  # type: ignore[no-untyped-def]
        del ctx, referer
        if url == archive_url:
            return (
                "<html><head><title>"
                "MIDA-622 [中文字幕](HD1080P) 示例标题 - BT综合区论坛 - Powered by Discuz! Archiver"
                "</title></head><body>"
                "› MIDA-622 [中文字幕](HD1080P) 示例标题<br/>"
                "配信開始日：2026-04-30<br/>"
                "商品発売日：2026-05-04<br/>"
                "収録時間：150分<br/>"
                f"{magnet}"
                "</body></html>",
                {"success": True, "blocker": "success", "status": 200},
            )
        if url == detail_url:
            return "", {
                "success": False,
                "blocker": "circuit_open",
                "page_state": "circuit_open",
            }
        raise AssertionError(url)

    plugin._fetch_html_with_meta = fake_fetch  # type: ignore[assignment]

    item = await plugin.fetch_detail({}, Candidate(external_id=tid, detail_url=detail_url, meta={}))

    assert item.title == "MIDA-622 [中文字幕](HD1080P) 示例标题"
    assert item.summary == "配信開始日：2026-04-30 商品発売日：2026-05-04"


@pytest.mark.asyncio
async def test_x1080x_fetch_detail_prefers_story_like_summary_over_release_metadata() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    tid = "1032301"
    archive_url = f"https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid={tid}"
    detail_url = f"https://agaghhh.cc/forum.php?mod=viewthread&tid={tid}"
    magnet = "magnet:?xt=urn:btih:4444444444444444444444444444444444444444&dn=story-summary"

    async def fake_fetch(ctx, url, *, referer=None):  # type: ignore[no-untyped-def]
        del ctx, referer
        if url == archive_url:
            return (
                "<html><head><title>"
                "MIDA-624 [中文字幕](HD1080P) 示例标题 - BT综合区论坛 - Powered by Discuz! Archiver"
                "</title></head><body>"
                "› MIDA-624 [中文字幕](HD1080P) 示例标题<br/>"
                "配信開始日：2026-04-30<br/>"
                "商品発売日：2026-05-04<br/>"
                "収録時間：121分<br/>"
                "6年ぶりに地元へ帰った妻は、再会した昔の仲間たちに囲まれ、忘れていた過去へ引き戻されていく。<br/>"
                "酔いに任せて理性を失った彼女は、夫に隠していた欲望を暴かれていく。<br/>"
                f"{magnet}"
                "</body></html>",
                {"success": True, "blocker": "success", "status": 200},
            )
        if url == detail_url:
            return "", {
                "success": False,
                "blocker": "circuit_open",
                "page_state": "circuit_open",
            }
        raise AssertionError(url)

    plugin._fetch_html_with_meta = fake_fetch  # type: ignore[assignment]

    item = await plugin.fetch_detail({}, Candidate(external_id=tid, detail_url=detail_url, meta={}))

    assert item.summary.startswith("6年ぶりに地元へ帰った妻は")


def test_x1080x_discover_uses_normal_thread_rows_before_global_notice_links() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244, "x1080x_page_limit": 1})
    list_url = "https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&archiver=1&page=1&filter=typeid&typeid=5479"
    list_html = (
        "<html><body>"
        "<tbody id='stickthread_148288'><tr><th>"
        "<a class='s xst' href='forum.php?mod=viewthread&tid=148288'>[公告] 防屏蔽</a>"
        "</th></tr></tbody>"
        "<tbody id='normalthread_1032566'><tr><th>"
        "<a class='s xst' href='forum.php?mod=viewthread&tid=1032566'>公告牌女郎 2026-05</a>"
        "</th></tr></tbody>"
        "<tbody id='normalthread_1032567'><tr><th>"
        "<a class='s xst' href='forum.php?mod=viewthread&tid=1032567'>正常影片</a>"
        "</th></tr></tbody>"
        "</body></html>"
    )

    async def fake_fetch_html_with_meta(ctx: dict, url: str, *, referer: str | None = None):  # type: ignore[no-untyped-def]
        del ctx, referer
        assert url == list_url
        return list_html, {}

    plugin._fetch_html_with_meta = fake_fetch_html_with_meta  # type: ignore[assignment]

    cands = asyncio.run(plugin.discover({"section": "中文字幕", "page_limit": 1}))

    assert [cand.external_id for cand in cands] == ["1032566", "1032567"]


def test_x1080x_extract_threads_does_not_fallback_to_sticky_only_notice_links() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    list_html = (
        "<html><body>"
        "<tbody id='stickthread_148288'><tr><th>"
        "<a class='s xst' href='forum.php?mod=viewthread&tid=148288'>[公告] 防屏蔽</a>"
        "</th></tr></tbody>"
        "</body></html>"
    )

    threads = plugin._extract_threads(list_html)

    assert threads == []


def test_x1080x_extract_threads_does_not_fallback_to_notice_only_links_without_normal_rows() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    list_html = "<html><body><div class='notice-list'><a class='s xst' href='forum.php?mod=viewthread&tid=148288'>[公告] 防屏蔽</a></div></body></html>"

    threads = plugin._extract_threads(list_html)

    assert threads == []


def test_x1080x_extract_threads_does_not_fallback_to_short_block_notice_title() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    list_html = "<html><body><a class='s xst' href='forum.php?mod=viewthread&tid=148288'>防屏蔽</a></body></html>"

    threads = plugin._extract_threads(list_html)

    assert threads == []


def test_x1080x_extract_threads_uses_normal_rows_even_when_anchor_class_changes() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    list_html = (
        "<html><body>"
        "<tbody id='stickthread_148288'><tr><th>"
        "<a class='s xst' href='forum.php?mod=viewthread&tid=148288'>[公告] 防屏蔽</a>"
        "</th></tr></tbody>"
        "<tbody id='normalthread_1032566'><tr><th>"
        "<a class='thread-title' href='forum.php?mod=viewthread&tid=1032566'>正常影片</a>"
        "</th></tr></tbody>"
        "</body></html>"
    )

    threads = plugin._extract_threads(list_html)

    assert threads == [{"tid": "1032566", "url": "https://agaghhh.cc/forum.php?mod=viewthread&tid=1032566", "title": "正常影片"}]


def test_x1080x_extract_threads_preserves_normal_title_containing_notice_word() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    list_html = (
        "<html><body>"
        "<tbody id='normalthread_1032566'><tr><th>"
        "<a class='s xst' href='forum.php?mod=viewthread&tid=1032566'>公告牌女郎 2026-05</a>"
        "</th></tr></tbody>"
        "</body></html>"
    )

    threads = plugin._extract_threads(list_html)

    assert threads == [{"tid": "1032566", "url": "https://agaghhh.cc/forum.php?mod=viewthread&tid=1032566", "title": "公告牌女郎 2026-05"}]


@pytest.mark.asyncio
async def test_x1080x_fetch_detail_reports_access_blocker_before_empty_magnet_persist() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    tid = "1032329"
    archive_url = f"https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid={tid}"
    detail_url = f"https://agaghhh.cc/forum.php?mod=viewthread&tid={tid}"

    async def fake_fetch(ctx, url, *, referer=None):  # type: ignore[no-untyped-def]
        del ctx, referer
        if url in {archive_url, detail_url}:
            return "", {
                "success": False,
                "blocker": "circuit_open",
                "page_state": "circuit_open",
                "challenge_seen_in_chain": True,
                "failure_reasons_in_chain": ["challenge", "circuit_open"],
            }
        raise AssertionError(url)

    plugin._fetch_html_with_meta = fake_fetch  # type: ignore[assignment]
    ctx: dict[str, object] = {}

    with pytest.raises(RuntimeError, match="circuit_open"):
        await plugin.fetch_detail(ctx, Candidate(external_id=tid, detail_url=detail_url, meta={}))

    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    assert [trace.step for trace in attempts] == ["archive", "detail"]
    assert all(trace.html_len == 0 and trace.magnet_count == 0 for trace in attempts)
    assert all(trace.page_state == "circuit_open" for trace in attempts)


@pytest.mark.asyncio
async def test_x1080x_fetch_detail_reports_missing_magnet_when_detail_is_readable_after_archive_blocker() -> None:
    plugin = X1080xPlugin({"x1080x_base_url": "https://agaghhh.cc", "x1080x_fid": 244})
    tid = "1032330"
    archive_url = f"https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid={tid}"
    detail_url = f"https://agaghhh.cc/forum.php?mod=viewthread&tid={tid}"

    async def fake_fetch(ctx, url, *, referer=None):  # type: ignore[no-untyped-def]
        del ctx, referer
        if url == archive_url:
            return "", {"success": False, "blocker": "circuit_open", "page_state": "circuit_open"}
        if url == detail_url:
            return "<html><body><td id='postmessage_1'>readable detail without magnet</td></body></html>", {
                "success": True,
                "blocker": "success",
                "page_state": "success",
                "status": 200,
            }
        raise AssertionError(url)

    plugin._fetch_html_with_meta = fake_fetch  # type: ignore[assignment]
    ctx: dict[str, object] = {}

    with pytest.raises(RuntimeError, match="x1080x 详情页未解析到 magnet"):
        await plugin.fetch_detail(ctx, Candidate(external_id=tid, detail_url=detail_url, meta={}))


def test_detail_trace_preserves_solver_metadata() -> None:
    from crawler.pipeline.detail_trace import record_detail_fetch_attempt

    ctx: dict[str, object] = {}
    record_detail_fetch_attempt(
        ctx,
        source="x1080x",
        external_id="1030288",
        detail_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288",
        step="detail",
        fetch_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288",
        html="<html></html>",
        magnets=[],
        fetch_meta={
            "success": False,
            "blocker": "challenge",
            "solver_name": "cloudflare_js",
            "solver_ok": False,
            "solver_failure_reason": "token_missing",
        },
    )

    attempts = ctx["detail_trace_collector"].attempts()  # type: ignore[index,union-attr]
    meta = attempts[0].fetch_meta
    assert meta["solver_name"] == "cloudflare_js"
    assert meta["solver_failure_reason"] == "token_missing"
