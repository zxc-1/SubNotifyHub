"""Run the ordinary website adapter against rendered JavaScript pages."""

import json
import os
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import async_playwright
from pydantic import TypeAdapter

from domain.media_workflows.search import SearchQuery
from integrations.media_workflows.search_sites import SearchSites
from ports.media_workflows.search import SearchStream
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.normalizer import RESOURCE_SECRET_PURPOSE, ResourceNormalizer
from services.media_workflows.stores.events import wall_time_ms

QUERY = SearchQuery("movie", 10378, "Big Buck Bunny", None, 2008, (), (), (), (), ("pan115",), ("magnet", "share"), False)
MAGNET = "magnet:?xt=urn:btih:" + "a" * 40


class Stopped(BaseException):
    pass


class Progress:
    def __init__(self, saved=None, stop=False):
        self.saved, self.stop = saved, stop
        self.attempts = 0

    @property
    def has_pages(self):
        return self.saved is not None

    def stream(self, index=0):
        return self.saved

    async def attempt(self):
        self.attempts += 1

    async def save(self, position, outcome, *, stream=0, done=False):
        # Serialize and reopen the same public checkpoint contract used by Jobs.
        self.saved = TypeAdapter(SearchStream).validate_json(json.dumps(asdict(SearchStream(position, outcome, done))))
        if self.stop and outcome.hits:
            raise Stopped


@pytest_asyncio.fixture
async def website(monkeypatch):
    async with async_playwright() as playwright:
        executable = os.environ.get("MEDIA_TEST_CHROMIUM")
        if executable is None and not Path(playwright.chromium.executable_path).exists():
            pytest.skip("Set MEDIA_TEST_CHROMIUM or install the Playwright Chromium test browser")
        browser = await playwright.chromium.launch(executable_path=executable, headless=True)
        state = {"search": None, "details": {}, "views": [], "loads": 0, "navigations": [], "forbidden": []}

        async def static_fetch(self, url, timeout):
            return httpx.Response(200, text=state["search"] or "<main></main>", headers={"Content-Type": "text/html"})

        monkeypatch.setattr("integrations.media_workflows.site_web_search.SiteWebSource._fetch_page", static_fetch)

        async def route(request):
            path = urlsplit(request.request.url).path
            if path == "/view":
                state["views"].append(request.request.post_data)
                await request.fulfill(content_type="application/json", body=json.dumps({"url": MAGNET}))
                return
            if path == "/unlock":
                state["forbidden"].append("unlock")
                await request.fulfill(status=500)
                return
            state["navigations"].append(path)
            body = state["search"] if path == "/discover" else state["details"].get(path, "<h1>Unexpected URL</h1>")
            await request.fulfill(content_type="text/html; charset=utf-8", body=body or "<main><p>未找到相关资源</p></main>")

        @asynccontextmanager
        async def pages(url, timeout):
            context = await browser.new_context()
            await context.route("**/*", route)
            page = await context.new_page()
            try:
                yield page
            finally:
                await context.close()

        state["factory"] = pages
        yield state
        await browser.close()


def tile(identifier, title="Big Buck Bunny", year=2008):
    return (
        f'<a class="ed-tile group block" href="/r/{identifier}" aria-label="{title}">'
        f'<strong title="{title}">{title}</strong><small>{year}</small><span>电影</span><span>1 分享</span></a>'
    )


def search(*tiles, more=None, asynchronous=False):
    initial = "".join(tiles)
    button = '<button id="more">加载更多</button>' if more else "<p>已经到底了</p>"
    script = ""
    if more:
        script = f"""document.querySelector('#more').onclick = () => {{
            document.querySelector('#results').insertAdjacentHTML('beforeend', {json.dumps(more)});
            document.querySelector('#more').outerHTML = '<p>已经到底了</p>'; }};"""
        if asynchronous:
            script = f"""document.querySelector('#more').onclick = () => {{
                document.querySelector('#more').outerHTML = '<span id="loading">继续加载...</span>';
                setTimeout(() => {{ document.querySelector('#results').insertAdjacentHTML('beforeend', {json.dumps(more)});
                document.querySelector('#loading').outerHTML = '<p>已经到底了</p>'; }}, 100); }};"""
    return f"""<main><div id="results" aria-busy="true"></div>{button}</main><script>setTimeout(() => {{
        document.querySelector("#results").innerHTML = {json.dumps(initial)};
        document.querySelector("#results").setAttribute("aria-busy", "false"); {script} }}, 30);</script>"""


def detail(identifier, *, locked=False, title="Big Buck Bunny (2008)", quality="2160p WEB-DL H265", delayed=False):
    action = "获取" if locked else "查看"
    endpoint = "/unlock" if locked else "/view"
    delay = 5000 if delayed else 20
    return f"""<main><h1>{title}</h1><ul><li class="hd-share-card"><h3>{quality}</h3>
        <button class="share-main-action" onclick="show()">{action}</button></li></ul></main>
        <div id="dialog" role="dialog" aria-modal="true" style="display:none">
        <h3>解锁详情</h3>
        <div class="hd-paper"><div><span>离线链接</span><code></code></div></div>
        <button onclick="this.parentNode.style.display='none'">完成</button></div>
        <code style="display:none">magnet:?xt=urn:btih:{"f" * 40}</code>
        <script>async function show() {{ const r = await fetch('{endpoint}', {{method:'POST', body:{json.dumps(identifier)}}});
        const v = await r.json(); setTimeout(() => {{ document.querySelector('#dialog code').textContent = v.url;
        document.querySelector('#dialog').style.display = 'block'; }}, {delay}); }}</script>"""


async def adapter(media_client, website, **settings):
    runtime = media_client.runtime
    sites = SearchSites(runtime.secrets, runtime.re0_account)
    sites.dian115_page_factory = website["factory"]
    config = SearchConfig.model_validate({"request_timeout_seconds": 2, **settings})
    return (await sites.sources(config, ResourceNormalizer(runtime.secrets, owner_ref="library:default")))["dian115"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "code"),
    [
        ('<footer>个人中心</footer><nav hidden aria-label="个人中心"><a href="/me">面板</a></nav>', "SEARCH_WEB_VISIBILITY_UNVERIFIED"),
        ("<main>请完成人机验证</main>", "SEARCH_WEB_CHALLENGE"),
    ],
)
async def test_account_verification_requires_a_visible_signed_in_panel(website, body, code):
    from domain.media_workflows.errors import MediaWorkflowError
    from integrations.media_workflows.dian115_web_search import verify_dian115_account

    website["details"]["/me"] = body
    async with website["factory"]("https://m.dian115.com/me", 2) as page:
        with pytest.raises(MediaWorkflowError) as exc:
            await verify_dian115_account(page, 2)
    assert exc.value.code == code
    assert website["navigations"] == ["/me"]
    assert website["views"] == website["forbidden"] == []


@pytest.mark.asyncio
async def test_default_web_mode_uses_dynamic_adapter(media_client, website):
    source = await adapter(media_client, website)
    assert type(source).__name__ == "Dian115WebSource"


@pytest.mark.asyncio
async def test_rendered_search_follows_observed_card_and_keeps_title_and_quality(media_client, website):
    website["search"] = search(tile("observed"))
    website["details"]["/r/observed"] = detail("observed")
    source = await adapter(media_client, website)
    result = await source.discover(QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code) == ("success", None)
    assert len(result.hits) == 1
    hit = result.hits[0]
    assert hit.evidence.title == "Big Buck Bunny"
    assert hit.evidence.year == 2008
    assert hit.evidence.quality["resolution"] == "2160p"
    assert hit.reported_tmdb_id is None
    assert hit.provenance[0].page == 1
    secret = await media_client.runtime.secrets.get(hit.secret_ref, purpose=RESOURCE_SECRET_PURPOSE, owner_ref="library:default", now_ms=0)
    assert secret["url"] == MAGNET
    assert MAGNET not in repr(result)
    assert website["views"] == ["observed"]
    assert website["forbidden"] == []
    assert await source.unlock_ready() is False


@pytest.mark.asyncio
async def test_waits_for_clicked_share_and_ignores_visible_links_outside_result(media_client, website):
    website["search"] = search(tile("observed"))
    unrelated = "magnet:?xt=urn:btih:" + "c" * 40
    website["details"]["/r/observed"] = f"<aside><code>{unrelated}</code></aside>" + detail("observed")
    source = await adapter(media_client, website)
    result = await source.discover(QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code) == ("success", None)
    assert [hit.source_ref["infohash"] for hit in result.hits] == ["a" * 40]
    assert website["views"] == ["observed"] and website["forbidden"] == []


@pytest.mark.asyncio
async def test_dialog_keeps_access_code_with_its_own_115_share_and_reads_numbered_links(media_client, website):
    website["search"] = search(tile("group"))
    share_urls = ("https://115.com/s/localone", "https://115.com/s/localtwo")
    extra_magnet = "magnet:?xt=urn:btih:" + "b" * 40
    rows = "".join(
        f'<div class="hd-paper"><div><span>访问码</span><code>{password}</code></div><div><span>完整链接</span><code>{url}</code></div></div>'
        for url, password in zip(share_urls, ("a123", "b456"), strict=True)
    )
    rows += f"""<div class="hd-paper"><div><div><span>离线链接 · 2 条</span><button>复制全部</button></div>
        <div><div><span>1</span><code>{MAGNET}</code></div><div><span>2</span><code>{extra_magnet}</code></div></div></div></div>"""
    website["details"]["/r/group"] = f"""<main><li class="hd-share-card">2160p
        <button class="share-main-action" onclick="document.querySelector('[role=dialog]').hidden=false">查看</button></li></main>
        <div role="dialog" aria-modal="true" hidden><h3>解锁详情</h3>{rows}</div>"""
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code) == ("success", None)
    secrets = [
        await media_client.runtime.secrets.get(hit.secret_ref, purpose=RESOURCE_SECRET_PURPOSE, owner_ref="library:default", now_ms=0) for hit in result.hits
    ]
    assert {item["url"]: item["password"] for item in secrets} == {share_urls[0]: "a123", share_urls[1]: "b456", MAGNET: None, extra_magnet: None}
    assert website["forbidden"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("visible_original", "year", "matches"),
    [("Big Buck Bunny", 2008, True), ("Big Buck Bunny", 2018, False), ("Another Movie", 2008, False)],
)
async def test_bare_magnet_uses_only_visible_original_title_and_year(media_client, website, visible_original, year, matches):
    website["search"] = search(tile("film", title="大雄兔"))
    page = detail("film", title=f"大雄兔 ({year})", quality="WEB 2160p x264")
    website["details"]["/r/film"] = page.replace("</h1>", f'</h1><p class="mt-1 text-sm text-muted">{visible_original}</p>')
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code) == ("success", None)
    (hit,) = result.hits
    assert bool(hit.evidence.episodes) is matches
    if visible_original == QUERY.title:
        assert (hit.evidence.title, hit.evidence.year) == (visible_original, year)
    assert hit.evidence.quality["resolution"] == "2160p"
    assert hit.reported_tmdb_id is None
    assert website["views"] == ["film"] and website["forbidden"] == []


@pytest.mark.asyncio
async def test_result_uses_its_displayed_filename_for_quality(media_client, website):
    website["search"] = search(tile("file"))
    page = detail("file", quality="MKV")
    release = "肥兔子邦尼 Big Buck Bunny(2008 荷兰)[WEB][4000x2250 60fps][movie][x264_AC-3 5.1][8bit]2D超4K 2160p+上下立体3D"
    website["details"]["/r/file"] = page.replace('<div class="hd-paper">', f'<div class="hd-paper"><p title="{release}">{release}</p>')
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    (hit,) = result.hits
    assert (hit.evidence.title, hit.evidence.year) == ("Big Buck Bunny", 2008)
    assert len(hit.evidence.episodes) == 1 and hit.evidence.episodes[0].tmdb_id == 10378
    assert hit.evidence.quality["resolution"] == "2160p"
    assert hit.evidence.quality["video_codec"] == "avc"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("original", "release_year", "matches"), [("Big Buck Bunny", 2008, True), ("Another Movie", 2008, False), ("Big Buck Bunny", 2018, False)]
)
async def test_bilingual_release_waits_for_visible_catalog_original(media_client, website, original, release_year, matches):
    website["search"] = search(tile("movie", title="大雄兔"))
    release = f"肥兔子邦尼 Big Buck Bunny({release_year} 荷兰)[WEB][4000x2250 60fps][movie][x264_AC-3 5.1][8bit]2D超4K 2160p+上下立体3D"
    body = detail("movie", title="大雄兔 (2008)", quality=release)
    body = body.replace('<div class="hd-paper">', f'<div class="hd-paper"><p title="{release}">{release}</p>')
    website["details"]["/r/movie"] = (
        body
        + f"""<script>
        setTimeout(() => document.querySelector('h1').insertAdjacentHTML('afterend',
        '<p class="mt-1 text-sm text-muted">{original}</p>'), 400);</script>"""
    )
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 6000)
    assert (result.status, result.error_code) == ("success", None)
    (hit,) = result.hits
    assert bool(hit.evidence.episodes) is matches
    if matches:
        assert (hit.evidence.title, hit.evidence.year) == ("Big Buck Bunny", 2008)
    assert hit.evidence.quality["resolution"] == "2160p" and website["forbidden"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("release", ["Different Movie (2008) 2160p", "Not Big Buck Bunny (2008) 2160p"])
async def test_release_with_same_year_and_different_title_keeps_conflicting_identity(media_client, website, release):
    website["search"] = search(tile("movie"))
    page = detail("movie", quality=release)
    website["details"]["/r/movie"] = page.replace('<div class="hd-paper">', f'<div class="hd-paper"><p title="{release}">{release}</p>')
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    (hit,) = result.hits
    assert hit.evidence.episodes == ()


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["解锁详情", "解锁并查看 · 5 积分", "免费解锁并查看"])
async def test_share_acquire_page_keeps_unlock_out_of_preview_and_continues(media_client, website, action):
    website["search"] = search(tile("bundle"), tile("ready"))
    website["details"]["/r/bundle"] = """<main><li class="hd-share-card">
        <button class="share-main-action" onclick="location.assign('/s/owned')">查看</button></li></main>"""
    website["details"]["/s/owned"] = f"""<article><section><button onclick="fetch('/unlock', {{method:'POST'}})">{action}</button></section></article>"""
    website["details"]["/r/ready"] = detail("ready")
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code) == ("partial", "SEARCH_WEB_ACCESS_RESTRICTED")
    assert [hit.source_ref["infohash"] for hit in result.hits] == ["a" * 40]
    assert website["views"] == ["ready"] and website["forbidden"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "body", "reason"),
    [("/login", "<main>请先登录</main>", "SEARCH_AUTH_REQUIRED"), ("/s/verify", "<main>请完成人机验证</main>", "SEARCH_WEB_CHALLENGE")],
)
async def test_view_navigation_reports_the_site_gate(media_client, website, path, body, reason):
    website["search"] = search(tile("result"))
    website["details"]["/r/result"] = f"""<main><li class="hd-share-card">
        <button class="share-main-action" onclick="location.assign('{path}')">查看</button></li></main>"""
    website["details"][path] = body
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    assert result.error_code == reason and result.hits == ()
    assert website["views"] == website["forbidden"] == []


@pytest.mark.asyncio
async def test_public_shell_redirect_to_plain_login_form_is_not_a_timeout(media_client, website):
    website["search"] = "<main></main><script>location.replace('/login')</script>"
    website["details"]["/login"] = '<form><input type="password"><button>登录</button></form>'
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code) == ("not_configured", "SEARCH_AUTH_REQUIRED")
    assert website["views"] == website["forbidden"] == []


@pytest.mark.asyncio
async def test_other_dialog_and_secondary_view_buttons_are_not_result_actions(media_client, website):
    website["search"] = search(tile("locked"), tile("observed"))
    website["details"]["/r/locked"] = detail("locked", locked=True).replace(
        "</li>", """<button onclick="fetch('/unlock',{method:'POST'})">查看</button></li>"""
    )
    website["details"]["/r/observed"] = (
        detail("observed")
        + f"""<div role="dialog" aria-modal="true"><h3>帮助</h3>
        <div class="hd-paper"><div><span>离线链接</span><code>magnet:?xt=urn:btih:{"c" * 40}</code></div></div></div>"""
    )
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code) == ("partial", "SEARCH_WEB_ACCESS_RESTRICTED")
    assert [hit.source_ref["infohash"] for hit in result.hits] == ["a" * 40]
    assert website["forbidden"] == [] and website["views"] == ["observed"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("heading", "expected_year"), [("大雄兔", 2008), ("另一部影片", None)])
async def test_listing_supplies_year_only_for_the_same_detail_heading(media_client, website, heading, expected_year):
    website["search"] = search(tile("film", title="大雄兔"))
    page = detail("film", title=heading)
    website["details"]["/r/film"] = page.replace("</h1>", '</h1><p class="mt-1 text-sm text-muted">Big Buck Bunny</p>')
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    (hit,) = result.hits
    assert (hit.evidence.title, hit.evidence.year) == ("Big Buck Bunny", expected_year)


@pytest.mark.asyncio
async def test_initial_application_shell_waits_for_async_search_results(media_client, website):
    website["search"] = f"""<header>点115</header><main>正在加载</main><script>
        setTimeout(() => {{ document.querySelector('main').innerHTML = {json.dumps(tile("later"))}; }}, 250);</script>"""
    website["details"]["/r/later"] = detail("later")
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    assert result.status == "success" and len(result.hits) == 1
    assert website["views"] == ["later"]


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", ["未找到相关资源", "暂无分享，第一个来分享一下？", "该大包资源暂无分享数据，可能已被管理员下架。"])
async def test_explicit_empty_detail_allows_next_search_card(media_client, website, empty):
    website["search"] = search(tile("empty"), tile("ready"))
    website["details"] = {"/r/empty": f"<main>{empty}</main>", "/r/ready": detail("ready")}
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    assert result.status == "success" and len(result.hits) == 1
    assert website["views"] == ["ready"]


@pytest.mark.asyncio
async def test_load_more_and_locked_card_report_partial_without_spending(media_client, website):
    website["search"] = search(tile("locked"), more=tile("ready"), asynchronous=True)
    website["details"] = {"/r/locked": detail("locked", locked=True), "/r/ready": detail("ready")}
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code, result.pages) == ("partial", "SEARCH_WEB_ACCESS_RESTRICTED", 2)
    assert len(result.hits) == 1 and result.hits[0].provenance[0].page == 2
    assert website["views"] == ["ready"] and website["forbidden"] == []


@pytest.mark.asyncio
async def test_reopened_checkpoint_keeps_hits_and_skips_already_viewed_cards(media_client, website):
    website["search"] = search(tile("first"), more=tile("second"))
    website["details"] = {"/r/first": detail("first"), "/r/second": detail("second")}
    progress = Progress(stop=True)
    with pytest.raises(Stopped):
        await (await adapter(media_client, website)).discover_pages(QUERY, (), wall_time_ms() + 5000, progress)
    assert website["views"] == ["first"]
    resumed = Progress(progress.saved)
    result = await (await adapter(media_client, website)).discover_pages(QUERY, (), wall_time_ms() + 5000, resumed)
    assert result.status == "success"
    assert len(result.hits) == 1
    assert website["views"] == ["first", "second"]
    assert resumed.saved.position.keyword == 1


@pytest.mark.asyncio
async def test_changed_order_on_resume_is_explicit_and_keeps_confirmed_hits(media_client, website):
    website["search"] = search(tile("first"), more=tile("second"))
    website["details"]["/r/first"] = detail("first")
    progress = Progress(stop=True)
    with pytest.raises(Stopped):
        await (await adapter(media_client, website)).discover_pages(QUERY, (), wall_time_ms() + 5000, progress)
    website["search"] = search(tile("replacement"), more=tile("first"))
    result = await (await adapter(media_client, website)).discover_pages(QUERY, (), wall_time_ms() + 5000, Progress(progress.saved))
    assert (result.status, result.error_code) == ("partial", "SEARCH_WEB_RESULTS_CHANGED")
    assert len(result.hits) == 1 and website["views"] == ["first"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ("<main>请先登录</main>", "not_configured", "SEARCH_AUTH_REQUIRED"),
        ("<title>Just a moment...</title><main>Verify you are human</main>", "unsupported", "SEARCH_WEB_CHALLENGE"),
        ("<main><p>未找到相关资源</p></main>", "success", None),
        ("<main><p>服务异常，请重试</p></main>", "failed", "SEARCH_WEB_NO_VISIBLE_RESOURCES"),
    ],
)
async def test_web_states_are_distinct_from_empty_success(media_client, website, body, status, code):
    website["search"] = body
    result = await (await adapter(media_client, website)).discover(QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code) == (status, code)
    assert website["views"] == website["forbidden"] == []


@pytest.mark.asyncio
async def test_page_budget_does_not_click_more_or_follow_outside_origin(media_client, website):
    website["search"] = search(tile("safe") + '<a class="ed-tile" href="https://elsewhere.invalid/r/external">External</a>', more=tile("later"))
    website["details"]["/r/safe"] = detail("safe")
    result = await (await adapter(media_client, website, max_pages=1)).discover(QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code, result.truncated) == ("partial", "SEARCH_BUDGET_EXCEEDED", True)
    assert website["views"] == ["safe"] and "/r/external" not in website["navigations"]


@pytest.mark.asyncio
async def test_failed_modal_does_not_save_card_as_finished(media_client, website):
    website["search"] = search(tile("delayed"))
    website["details"]["/r/delayed"] = detail("delayed", delayed=True)
    progress = Progress()
    result = await (await adapter(media_client, website, request_timeout_seconds=1)).discover_pages(QUERY, (), wall_time_ms() + 5000, progress)
    assert (result.status, result.error_code) == ("failed", "SEARCH_SOURCE_TIMEOUT")
    assert result.hits == ()
    assert progress.saved is None or progress.saved.position.observed == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "status", "reason"),
    [
        ("login", "not_configured", "SEARCH_AUTH_REQUIRED"),
        ("challenge", "unsupported", "SEARCH_WEB_CHALLENGE"),
    ],
)
async def test_gateway_failure_keeps_login_or_challenge_classification(media_client, monkeypatch, state, status, reason):
    from web_access.models import PageSnapshot
    from web_access.service import page_service

    async def open_page(request):
        return PageSnapshot(False, request.url, request.url, "stealth", 403, None, None, None, page_state=state)

    monkeypatch.setattr(page_service, "open", open_page)
    runtime = media_client.runtime
    sources = await SearchSites(runtime.secrets, runtime.re0_account).sources(SearchConfig(), ResourceNormalizer(runtime.secrets, owner_ref="library:default"))
    progress = Progress()
    result = await sources["dian115"].discover_pages(QUERY, (), wall_time_ms() + 5000, progress)
    assert (result.status, result.error_code) == (status, reason)
    assert result.requests == progress.attempts == 1


@pytest.mark.asyncio
async def test_dynamic_browser_is_used_by_the_subscription_search_http_entry(tmp_path, website):
    from tests.integration.media_workflows.test_public_site_sources import _results, _submit, site_app

    website["search"] = search(tile("film", title="Film", year=2024))
    website["details"]["/r/film"] = detail("film", title="Film (2024)")
    async with site_app(tmp_path, "web", sources=("dian115",)) as (runtime, client, sub, _):
        runtime.search_sites.web_fetch = None
        runtime.search_sites.dian115_page_factory = website["factory"]
        status = (await client.get("/api/media/search/sources")).json()["data"]["items"]
        assert next(row for row in status if row["id"] == "dian115")["supports_pagination"]
        result = await _results(runtime, client, await _submit(client, sub))
        assert result["counts"]["accepted"] == 1
        assert website["views"] == ["film"] and website["forbidden"] == []
