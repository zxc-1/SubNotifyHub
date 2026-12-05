import asyncio
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio

from domain.media_workflows.search import SearchQuery
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.config import Dian115Config, Re0Config, SearchConfig
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.search.normalizer import RESOURCE_SECRET_PURPOSE, ResourceNormalizer
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.secrets import SecretsStore

_QUERY = SearchQuery("movie", 12, "Requested", None, 2024, (), (), (), (), (), ("share", "magnet"), False)
_MAGNET = "magnet:?xt=urn:btih:" + "ab" * 20


def _html(content: str, status_code: int = 200) -> httpx.Response:
    return httpx.Response(status_code, text=content, headers={"Content-Type": "text/html; charset=utf-8"})


@pytest_asyncio.fixture
async def web_store(tmp_path):
    path = tmp_path / "public.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        yield db, SecretsStore(db, MediaSecretVault.initialize(path))
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("source_id", ("dian115", "re0"))
@pytest.mark.parametrize("second_has_hit", (True, False))
async def test_explicit_empty_keyword_advances_to_later_search_terms(web_store, source_id, second_has_hit):
    from integrations.media_workflows.site_web_search import SiteWebSource, public_search_url

    _, secrets = web_store
    terms = ("别名", "Requested")
    calls = []

    async def fetch(url, timeout):
        calls.append(url)
        if url == public_search_url(source_id, terms[1]) and second_has_hit:
            return _html(f'<main><article><h2>Requested (2024)</h2><a href="{_MAGNET}">磁力</a></article></main>')
        return _html("<main><h1>搜索结果</h1><p>未找到相关资源</p></main>")

    source = SiteWebSource(source_id, SearchConfig(), ResourceNormalizer(secrets, owner_ref="library:default"), fetch=fetch)
    result = await source.discover(_QUERY, terms, wall_time_ms() + 5000)
    assert calls == [public_search_url(source_id, term) for term in terms]
    assert (result.status, result.error_code, result.requests, result.pages) == ("success", None, 2, 2)
    assert [hit.evidence.title for hit in result.hits] == (["Requested"] if second_has_hit else [])


@pytest.mark.parametrize(
    ("source_id", "host", "path", "parameters"),
    [
        ("dian115", "m.dian115.com", "/discover", {"q": ["影片 & #1"]}),
        ("re0", "re0.me", "/search", {"query": ["影片 & #1"], "type": ["multi"], "page": ["1"]}),
    ],
)
def test_public_url_uses_fixed_origin_and_encodes_query(source_id, host, path, parameters):
    from integrations.media_workflows.site_web_search import public_search_url

    url = urlsplit(public_search_url(source_id, "影片 & #1"))
    assert (url.scheme, url.netloc, url.path, url.fragment) == ("https", host, path, "")
    assert parse_qs(url.query) == parameters
    with pytest.raises(ValueError):
        public_search_url("https://other.invalid", "Requested")


@pytest.mark.asyncio
@pytest.mark.parametrize("source_id", ["dian115", "re0"])
async def test_visible_resources_keep_observed_titles_and_local_passwords(tmp_path, source_id):
    from integrations.media_workflows.site_web_search import SiteWebSource, public_search_url

    html = f"""
        <main>
          <h1>Search for Requested</h1>
          <article><h2>Visible Movie (2023)</h2>
            <p><a href="https://115.com/s/first">网盘</a> 提取码：k7mq</p>
            <p><a href="https://pan.quark.cn/s/second">链接</a> 密码：xy2</p>
            <template><a href="https://115.com/s/notshown">Resource</a></template>
            <p hidden>提取码：hidden</p>
          </article>
          <div><h3>Magnet Film (2022)</h3><p>{_MAGNET}</p></div>
          <p><a href="https://115.com/s/untitled">链接</a></p>
          <article><h2>Plain Text (2019)</h2>
            <p>https://115.com/s/plaintext <span>提取码：</span><b>text42</b></p>
            <p><a href="https://115.com/s/unrelated">分享链接</a></p>
          </article>
          <p><a href="https://115.com/s/english">International Film access code: english42</a></p>
          <a href="/movie/site-details">Site details</a>
          <a href="https://pan.quark.cn/download">App download</a>
          <script>const share = 'https://115.com/s/private';</script>
          <div style="display: none"><a href="https://115.com/s/csshidden">Title</a></div>
          <details><summary>More</summary><a href="https://115.com/s/collapsed">Title</a></details>
          <iframe>https://115.com/s/fallback</iframe>
          <a data-url="https://115.com/s/hiddenvalue" href="#" aria-hidden="true">Hidden</a>
        </main>
    """
    requests = []

    async def fetch(url, timeout):
        requests.append((url, timeout))
        return _html(html)

    path = tmp_path / "site-search.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        secrets = SecretsStore(db, MediaSecretVault.initialize(path))
        normalizer = ResourceNormalizer(secrets, owner_ref="library:default")
        source = SiteWebSource(source_id, SearchConfig(), normalizer, fetch=fetch)
        result = await source.discover(_QUERY, (), wall_time_ms() + 4000)
        assert result.status == "success" and result.error_code is None
        assert result.user_entry_url == public_search_url(source_id, "Requested")
        assert result.requests == result.pages == 1
        assert await source.unlock_ready() is False
        assert len(requests) == 1 and requests[0][0] == result.user_entry_url
        assert 0 < requests[0][1] <= 4
        records = {}
        for hit in result.hits:
            assert hit.access_state == "ready"
            assert hit.reported_tmdb_id is None and not hit.evidence.episodes
            assert hit.provenance[0].query == "Requested"
            resource = await secrets.get(hit.secret_ref, purpose=RESOURCE_SECRET_PURPOSE, owner_ref="library:default", now_ms=0)
            records[resource["url"]] = (hit.evidence.title, resource["password"])
        assert records == {
            "https://115.com/s/first": ("Visible Movie", "k7mq"),
            "https://pan.quark.cn/s/second": ("Visible Movie", "xy2"),
            _MAGNET: ("Magnet Film", None),
            "https://115.com/s/untitled": ("", None),
            "https://115.com/s/plaintext": ("Plain Text", "text42"),
            "https://115.com/s/unrelated": ("Plain Text", None),
            "https://115.com/s/english": ("International Film", "english42"),
        }
        # 结果里的 secret_ref 是随机十六进制，提取码要带 a-f 以外的字母，否则会被随机 ID 偶然包含
        assert "k7mq" not in repr(result)
        assert "english42" not in repr(result)
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "status", "reason"),
    [
        (
            _html("<title>Attention Required! | Cloudflare</title><h1>Sorry, you have been blocked</h1>", 403),
            "unsupported",
            "SEARCH_WEB_CHALLENGE",
        ),
        (httpx.Response(200, headers={"cf-mitigated": "challenge"}), "unsupported", "SEARCH_WEB_CHALLENGE"),
        (_html('<form><div class="h-captcha" data-sitekey="test"></div></form>'), "unsupported", "SEARCH_WEB_CHALLENGE"),
        (httpx.Response(302, headers={"Location": "/login?next=%2Fsearch"}), "not_configured", "SEARCH_AUTH_REQUIRED"),
        (httpx.Response(401), "not_configured", "SEARCH_AUTH_REQUIRED"),
        (
            _html('<main><form><label>请输入密码</label><input type="password"></form></main>'),
            "not_configured",
            "SEARCH_AUTH_REQUIRED",
        ),
        (_html("<main><p>需会员等级 2 或支付积分方可查看</p></main>"), "unsupported", "SEARCH_WEB_ACCESS_RESTRICTED"),
        (httpx.Response(402), "unsupported", "SEARCH_WEB_ACCESS_RESTRICTED"),
        (httpx.Response(429), "failed", "PROVIDER_RATE_LIMITED"),
        (httpx.Response(302, headers={"Location": "https://other.invalid/search"}), "unsupported", "SEARCH_WEB_REDIRECT"),
        (httpx.Response(302, headers={"Location": "https://other.invalid/login"}), "unsupported", "SEARCH_WEB_REDIRECT"),
        (_html('<meta http-equiv="refresh" content="0; url=/login">'), "unsupported", "SEARCH_WEB_REDIRECT"),
        (_html('<div id="app"></div><script src="/assets/app.js"></script>'), "unsupported", "SEARCH_WEB_NO_VISIBLE_RESOURCES"),
        (_html('<main><a href="/movie/movie-slug">Movie title</a></main>'), "unsupported", "SEARCH_WEB_NO_VISIBLE_RESOURCES"),
        (httpx.Response(200, json={"items": ["https://115.com/s/hidden"]}), "unsupported", "SEARCH_SCHEMA_UNSUPPORTED"),
    ],
)
async def test_unverified_pages_report_reason_and_stop(response, status, reason):
    from integrations.media_workflows.site_web_search import SiteWebSource, public_search_url

    requests = []

    async def fetch(url, timeout):
        requests.append(url)
        return response

    source = SiteWebSource("re0", SearchConfig(), ResourceNormalizer(None, owner_ref="library:default"), fetch=fetch)
    outcome = await source.discover(_QUERY, ("first", "second"), wall_time_ms() + 5000)
    assert (outcome.status, outcome.error_code, outcome.hits) == (status, reason, ())
    assert outcome.user_entry_url == public_search_url("re0", "first")
    assert requests == [outcome.user_entry_url]


@pytest.mark.asyncio
async def test_exhausted_deadline_never_fetches_and_fetch_timeout_is_reported():
    from integrations.media_workflows.site_web_search import SiteWebSource

    calls = 0

    async def fetch(url, timeout):
        nonlocal calls
        calls += 1
        await asyncio.sleep(10)

    source = SiteWebSource("dian115", SearchConfig(), ResourceNormalizer(None, owner_ref="library:default"), fetch=fetch)
    expired = await source.discover(_QUERY, (), wall_time_ms() - 1)
    assert (expired.error_code, expired.requests, calls) == ("SEARCH_BUDGET_EXCEEDED", 0, 0)
    timeout = await source.discover(_QUERY, (), wall_time_ms() + 50)
    assert (timeout.error_code, timeout.requests, calls) == ("SEARCH_SOURCE_TIMEOUT", 1, 1)


@pytest.mark.asyncio
async def test_network_reads_only_fixed_url_and_aborts_oversized_stream(monkeypatch):
    from integrations.media_workflows import site_web_search

    opened = []
    yielded = []

    class PageStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for chunk in (b"x" * 9, b"y" * 9, b"z" * 9):
                yielded.append(chunk)
                yield chunk

    def respond(request):
        assert request.method == "GET"
        assert "authorization" not in request.headers and "cookie" not in request.headers
        assert request.headers["accept-encoding"] == "identity"
        opened.append(str(request.url))
        return httpx.Response(200, headers={"Content-Type": "text/html", "Set-Cookie": "ignore=me"}, stream=PageStream())

    client = httpx.AsyncClient

    def client_for_test(**kwargs):
        assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False
        return client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(site_web_search.httpx, "AsyncClient", client_for_test)
    config = SearchConfig(
        max_result_bytes=16,
        re0=Re0Config(base_url="https://other.invalid", credential_ref="unused"),
        dian115=Dian115Config(credential_ref="unused"),
    )
    source = site_web_search.SiteWebSource("re0", config, ResourceNormalizer(None, owner_ref="library:default"))
    outcome = await source.discover(_QUERY, ("first", "second"), wall_time_ms() + 5000)
    assert outcome.error_code == "SEARCH_RESPONSE_TOO_LARGE" and not outcome.hits
    assert opened == ["https://re0.me/search?query=first&type=multi&page=1"]
    assert len(yielded) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("markup", "outcome", "code", "visible"),
    [
        (
            "<style>.paywall-only, #hidden-extra { display: none !important }</style>",
            "success",
            None,
            ["Public Film"],
        ),
        ('<link rel="stylesheet" href="/assets/results.css">', "unsupported", "SEARCH_WEB_VISIBILITY_UNVERIFIED", []),
        ("<style>@media (max-width: 800px) { article { display: none } }</style>", "unsupported", "SEARCH_WEB_VISIBILITY_UNVERIFIED", []),
    ],
)
async def test_author_styles_preserve_only_provably_visible_results(web_store, markup, outcome, code, visible):
    from integrations.media_workflows.site_web_search import SiteWebSource, public_search_url

    db, store = web_store
    html = (
        markup
        + """
        <main>
          <article class="paywall-only"><h2>Hidden Film</h2><a href="https://115.com/s/hidden">分享链接</a></article>
          <article id="hidden-extra"><h2>Also Hidden</h2><a href="https://115.com/s/hiddenextra">分享链接</a></article>
          <article><h2>Public Film</h2><a href="https://115.com/s/public">分享链接</a></article>
        </main>"""
    )

    async def fetch(url, timeout):
        return _html(html)

    source = SiteWebSource("re0", SearchConfig(), ResourceNormalizer(store, owner_ref="local"), fetch=fetch)
    result = await source.discover(_QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code, [hit.evidence.title for hit in result.hits]) == (outcome, code, visible)
    assert len(await db.fetchall("SELECT 1 FROM mw_secrets")) == len(visible)
    assert result.user_entry_url == public_search_url("re0", "Requested")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("gate", "reason"),
    [
        ("会员专享", "SEARCH_WEB_ACCESS_RESTRICTED"),
        ('<form>请先登录<input type="password"></form>', "SEARCH_AUTH_REQUIRED"),
        ("<span>会员</span><strong>专享</strong>", "SEARCH_WEB_ACCESS_RESTRICTED"),
        ("<span>请先</span><strong>登录</strong>", "SEARCH_AUTH_REQUIRED"),
    ],
)
async def test_partial_access_skips_only_the_gated_card(web_store, gate, reason):
    from integrations.media_workflows.site_web_search import SiteWebSource

    db, store = web_store
    markup = f"""<main>
        <article><h2>Members Film</h2>{gate}<a href="https://115.com/s/members">链接</a></article>
        <article><h2>Public Film</h2><a href="https://115.com/s/public">分享链接</a></article>
    </main>"""

    async def fetch(url, timeout):
        return _html(markup)

    source = SiteWebSource("dian115", SearchConfig(), ResourceNormalizer(store, owner_ref="local"), fetch=fetch)
    result = await source.discover(_QUERY, ("First", "Second"), wall_time_ms() + 5000)
    assert (result.status, result.error_code, result.requests) == ("partial", reason, 1)
    assert [hit.evidence.title for hit in result.hits] == ["Public Film"]
    assert len(await db.fetchall("SELECT 1 FROM mw_secrets")) == 1
    assert "members" not in str(await store.get(result.hits[0].secret_ref, purpose=RESOURCE_SECRET_PURPOSE, owner_ref="local", now_ms=0))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "notice",
    [
        "<p>请先登录</p>",
        "<div><h2>访问提示</h2>请先登录</div>",
        "<article>请先登录</article>",
        '<article role="alert"><h2>访问提示</h2>请先登录</article>',
    ],
)
async def test_page_wide_gate_applies_to_all_cards(web_store, notice):
    from integrations.media_workflows.site_web_search import SiteWebSource

    db, store = web_store

    async def fetch(url, timeout):
        return _html(f'<main>{notice}<article><h2>Film</h2><a href="https://115.com/s/restricted">链接</a></article></main>')

    source = SiteWebSource("dian115", SearchConfig(), ResourceNormalizer(store, owner_ref="local"), fetch=fetch)
    result = await source.discover(_QUERY, (), wall_time_ms() + 5000)
    assert (result.status, result.error_code, result.hits) == ("not_configured", "SEARCH_AUTH_REQUIRED", ())
    assert not await db.fetchall("SELECT 1 FROM mw_secrets")


@pytest.mark.asyncio
@pytest.mark.parametrize(("header", "delay_ms"), [("15", 15_000), ("Thu, 01 Jan 1970 00:02:10 GMT", 30_000), ("malformed", None), ("9" * 70, None)])
async def test_rate_limit_publishes_valid_server_retry_time(monkeypatch, header, delay_ms):
    from integrations.media_workflows import site_web_search

    now = 100_000
    monkeypatch.setattr(site_web_search, "wall_time_ms", lambda: now)

    async def fetch(url, timeout):
        return httpx.Response(429, headers={"Retry-After": header})

    source = site_web_search.SiteWebSource("re0", SearchConfig(), ResourceNormalizer(None, owner_ref="local"), fetch=fetch)
    result = await source.discover(_QUERY, ("First", "Second"), now + 5000)
    assert (result.error_code, result.requests, result.retry_at_ms) == ("PROVIDER_RATE_LIMITED", 1, now + delay_ms if delay_ms is not None else None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tainted",
    [
        "https://115.com/s/private?code=private",
        "pan.quark.cn/s/private",
        "分享口令：private",
        "access code: private",
        "https%3A%2F%2F115.com%2Fs%2Fprivate",
        _MAGNET,
    ],
)
async def test_search_query_never_sends_or_exposes_resource_access_material(tainted):
    from integrations.media_workflows.site_web_search import SiteWebSource, public_search_url

    sent = []

    async def fetch(url, timeout):
        sent.append(url)
        return httpx.Response(429)

    source = SiteWebSource("re0", SearchConfig(), ResourceNormalizer(None, owner_ref="local"), fetch=fetch)
    rejected = await source.discover(replace(_QUERY, title=tainted), (), wall_time_ms() + 5000)
    assert (rejected.error_code, rejected.requests, sent) == ("SEARCH_WEB_QUERY_REQUIRED", 0, [])
    assert rejected.user_entry_url == public_search_url("re0", tainted) == public_search_url("re0", "")
    clean = await source.discover(_QUERY, (tainted, "Ordinary Film"), wall_time_ms() + 5000)
    assert sent == [public_search_url("re0", "Ordinary Film")] == [clean.user_entry_url]
