"""Discover Point115 resources through its rendered, ordinary website."""

import asyncio
import re
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from hashlib import sha256
from typing import Any
from urllib.parse import urljoin, urlsplit

from playwright.async_api import Error as BrowserError
from playwright.async_api import TimeoutError as BrowserTimeout

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceProvenance, SearchQuery, SourceOutcome
from integrations.media_workflows.site_web_search import SiteWebSource, VisibleResource, visible_resource_url
from ports.media_workflows.search import PageProgress, SearchPosition, resume_stream
from services.media_workflows.config import SearchConfig
from services.media_workflows.library.parser import normalized_title
from services.media_workflows.search.coordinator import SourceHits
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.search.site_links import is_empty_search_notice, public_search_term, public_search_url
from services.media_workflows.stores.events import wall_time_ms

PageFactory = Callable[[str, float], AbstractAsyncContextManager[Any]]
_ORIGIN = "https://m.dian115.com"
_SESSION = "native-search:dian115"
_CHALLENGE = re.compile(r"just a moment|verify (?:that )?you are human|确认您是人类|请完成人机验证", re.I)
_LOGIN = re.compile(r"(?:请先|必须|需要)(?:登录|登陆)|(?:登录|登陆)后(?:才|方)?(?:可|继续|查看)|sign in to continue", re.I)
_VISIBLE = "el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})"
_VISIBLE_TEXTS = """elements => elements
    .filter(el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}))
    .map(el => el.innerText.trim()).filter(Boolean)"""
_RESULT_LINKS = (
    'span:text-is("完整链接"):visible + code:visible, span:text-is("离线链接"):visible + code:visible, '
    'div:has(> span:text-matches("^离线链接 *·"):visible) + div > div > code:visible'
)
_EMPTY_VIEW = re.compile("没有可显示的链接|该分享暂无可展示的访问信息")
_VIEW_HEADING = re.compile(r"^解锁(?:详情|成功)(?:（\d+ 条）)?$")
_TITLE_YEAR = re.compile(r"\s*\(((?:19|20)\d{2})\)\s*$")
_BILINGUAL_SEPARATOR = re.compile(r"(?<=[\u3400-\u9fff])\s+(?=[A-Za-z])|(?<=[A-Za-z])\s+(?=[\u3400-\u9fff])|\s+[|/]\s+")


def dian115_page_request(url: str, timeout: float):
    from web_access.models import PageRequest

    return PageRequest(
        source="dian115",
        url=url,
        purpose="native_resource_search",
        session_key=_SESSION,
        force_mode="stealth",
        stealth_backend="cloakbrowser",
        allow_cache=False,
        timeout_ms=max(1, int(timeout * 1000)),
        require_visible_text=True,
        runtime_hints={"challenge_click_verify": False},
    )


@asynccontextmanager
async def open_dian115_page(url: str, timeout: float):
    from web_access.service import SHARED_SESSION_MANAGER, page_service

    snapshot = await page_service.open(dian115_page_request(url, timeout))
    if snapshot.page_state == "challenge" or _CHALLENGE.search((snapshot.title or "") + " " + (snapshot.text or "")):
        raise MediaWorkflowError("SEARCH_WEB_CHALLENGE", "Point115 requires browser verification")
    if snapshot.page_state == "login":
        raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "Point115 requires a signed-in browser session")
    client = SHARED_SESSION_MANAGER.get_session_client(_SESSION, backend_name="cloakbrowser")
    context = client.get("context") if isinstance(client, dict) else None
    if not snapshot.ok or context is None:
        raise MediaWorkflowError("SEARCH_WEB_NETWORK_UNAVAILABLE", "Point115 browser session is unavailable")
    page = await context.new_page()
    try:
        yield page
    finally:
        await page.close()


async def verify_dian115_account(page: Any, timeout: float) -> None:
    timeout_ms = max(1, int(timeout * 1000))
    response = await page.goto(f"{_ORIGIN}/me", wait_until="domcontentloaded", timeout=timeout_ms)
    if response is not None and response.status == 401:
        raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "Point115 requires a signed-in browser session")
    try:
        signal = await page.wait_for_function(
            """([origin, challenge, login]) => {
                if (location.origin !== origin) return "SEARCH_WEB_REDIRECT";
                const text = document.body?.innerText || "";
                if (new RegExp(challenge, "i").test(document.title + " " + text)) return "SEARCH_WEB_CHALLENGE";
                const path = location.pathname.replace(/\\/$/, "");
                if (path === "/login" || path === "/signin") return "SEARCH_AUTH_REQUIRED";
                const panel = document.querySelector('nav[aria-label="个人中心"] a[href="/me"]');
                if (path === "/me" && panel?.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return "ready";
                if (new RegExp(login, "i").test(text)) return "SEARCH_AUTH_REQUIRED";
                return false;
            }""",
            arg=[_ORIGIN, _CHALLENGE.pattern, _LOGIN.pattern],
            timeout=timeout_ms,
        )
    except BrowserTimeout:
        raise MediaWorkflowError("SEARCH_WEB_VISIBILITY_UNVERIFIED", "Point115 did not display the signed-in account panel") from None
    state = await signal.json_value()
    if state != "ready":
        raise MediaWorkflowError(state, "Point115 did not open the signed-in account page")
    if response is None or response.status >= 400:
        raise MediaWorkflowError("SEARCH_WEB_HTTP_ERROR", "Point115 account page request failed")


def _detail_url(href: str) -> str | None:
    url = urljoin(_ORIGIN, href)
    parsed = urlsplit(url)
    if parsed.scheme == "https" and parsed.netloc == "m.dian115.com" and re.fullmatch(r"/[rs]/[A-Za-z0-9_-]+/?", parsed.path):
        return url
    return None


def _prefix(cards: list[dict], length: int) -> str:
    return sha256("\n".join(card["url"] for card in cards[:length]).encode()).hexdigest()


def _resource_title(media_title: str, filenames: list[str], share_text: str) -> str:
    fields = list(dict.fromkeys((*filenames, *share_text.splitlines())))
    if year := _TITLE_YEAR.search(media_title):
        catalog_name = normalized_title(media_title[: year.start()])
        release_year = re.compile(rf"[(\[（【]\s*({year[1]})(?=[)\]）】\s])")
        for index, field in enumerate(fields):
            repeat = release_year.search(field)
            if repeat and catalog_name in {normalized_title(name) for name in _BILINGUAL_SEPARATOR.split(field[: repeat.start()])}:
                # A matching bilingual filename may repeat the catalog date in "(2008 荷兰)".
                fields[index] = field[: repeat.start(1)] + field[repeat.end(1) :]
    return " ".join((media_title, *fields))


class _SearchRun:
    """Counters and resume state shared by one Point115 web discovery run."""

    def __init__(self, saved, hits: SourceHits, progress: PageProgress | None, entry: str) -> None:
        self.saved = saved
        self.hits = hits
        self.progress = progress
        self.requests, self.pages = saved.outcome.requests, saved.outcome.pages
        self.restriction = saved.outcome.error_code if saved.outcome.error_code == "SEARCH_WEB_ACCESS_RESTRICTED" else None
        self.entry = entry

    def outcome(self, code=None, *, truncated=False) -> SourceOutcome:
        code = code or self.restriction
        status = "success"
        if code:
            status = {
                "SEARCH_AUTH_REQUIRED": "not_configured",
                "SEARCH_WEB_CHALLENGE": "unsupported",
                "SEARCH_WEB_ACCESS_RESTRICTED": "unsupported",
            }.get(code, "failed")
        if self.hits.values() and (code or truncated):
            status = "partial"
        return SourceOutcome(
            "dian115", status, self.hits.values(), self.requests, self.pages, truncated or self.hits.clipped_rejections, code, None, {}, self.entry
        )

    async def attempt(self) -> None:
        if self.progress:
            await self.progress.attempt()
        self.requests += 1


class Dian115WebSource(SiteWebSource):
    def __init__(self, config: SearchConfig, normalizer: ResourceNormalizer, *, page_factory: PageFactory | None = None) -> None:
        super().__init__("dian115", config, normalizer)
        self.page_factory = page_factory or open_dian115_page

    async def _text(self, page) -> str:
        if not page.url.startswith(_ORIGIN + "/"):
            raise MediaWorkflowError("SEARCH_WEB_REDIRECT", "Point115 navigated outside its verified origin")
        text = await page.locator("body").inner_text()
        if len(text.encode()) > self._max_bytes:
            raise MediaWorkflowError("SEARCH_RESPONSE_TOO_LARGE", "Rendered Point115 page exceeds its budget")
        if _CHALLENGE.search(await page.title() + " " + text):
            raise MediaWorkflowError("SEARCH_WEB_CHALLENGE", "Point115 requires browser verification")
        if _LOGIN.search(text) or re.search(r"/(?:login|signin)(?:/|$)", urlsplit(page.url).path):
            raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "Point115 requires a signed-in browser session")
        return text

    async def _navigate(self, page, url):
        response = await page.goto(url, wait_until="domcontentloaded")
        if urlsplit(page.url).netloc != "m.dian115.com":
            raise MediaWorkflowError("SEARCH_WEB_REDIRECT", "Point115 navigated outside its verified origin")
        await page.wait_for_function(
            """([origin, selector]) => {
            if (location.origin !== origin || ["/login", "/signin"].includes(location.pathname.replace(/\\/$/, ""))) return true;
            const visible = el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
            if (!document.body || Array.from(document.querySelectorAll('[aria-busy="true"]')).some(visible)) return false;
            if (Array.from(document.querySelectorAll(selector)).some(visible)) return true;
            const text = document.body.innerText + '\\n' + document.title;
            return /未找到.*(?:资源|结果)|(?:没有|暂无|无).*相关(?:资源|结果)|暂无分享|请先登录|登录后|服务异常|请求失败|加载失败/i.test(text) ||
                /no (?:search )?results|just a moment|verify (?:that )?you are human|确认您是人类|请完成人机验证/i.test(text);
        }""",
            arg=[_ORIGIN, "a.ed-tile[href]" if urlsplit(url).path == "/discover" else "li.hd-share-card .share-main-action"],
        )
        text = await self._text(page)
        if response is not None and response.status >= 400:
            raise MediaWorkflowError("SEARCH_WEB_HTTP_ERROR", "Point115 page request failed")
        return text

    async def _cards(self, page) -> list[dict]:
        observed = await page.locator("a.ed-tile[href]").evaluate_all("""elements => elements
            .filter(el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}))
            .map(el => ({href: el.getAttribute('href'),
                title: el.querySelector('strong')?.innerText || el.getAttribute('aria-label') || '',
                year: el.querySelector('small')?.innerText || ''}))""")
        cards, seen = [], set()
        for item in observed:
            if (url := _detail_url(item["href"])) and url not in seen:
                seen.add(url)
                year = re.search(r"\b(?:19|20)\d{2}\b", item["year"])
                title = item["title"] + (f" ({year[0]})" if year else "")
                cards.append({"url": url, "title": title})
        return cards

    async def _detail_title(self, page, fallback: str, query: SearchQuery) -> str:
        heading = page.locator("h1:visible").first
        if not await heading.count():
            return fallback
        title = (await heading.inner_text()).strip()
        if title and normalized_title(title) == normalized_title(_TITLE_YEAR.sub("", fallback)):
            title = fallback
        names = {normalized_title(value) for value in (query.title, query.original_title) if value}
        original = heading.locator("+ p.mt-1.text-muted")
        aliases = await original.evaluate_all(_VISIBLE_TEXTS)
        if not aliases and normalized_title(_TITLE_YEAR.sub("", title)) not in names:
            # The site fetches the original title after rendering the initial share cards.
            labels = normalized_title(" ".join(await page.locator("li.hd-share-card:visible").all_inner_texts()))
            if any(name and name in labels for name in names):
                try:
                    await original.first.wait_for(state="visible", timeout=self.config.request_timeout_seconds * 1000)
                except BrowserTimeout:
                    return title or fallback
                aliases = await original.evaluate_all(_VISIBLE_TEXTS)
        if aliases and normalized_title(aliases[0]) in names:
            year = _TITLE_YEAR.search(title)
            return f"{aliases[0]} {year[0].strip()}" if year else aliases[0]
        return title or fallback

    async def _view_resources(self, page, media_title: str, share_text: str) -> list[VisibleResource] | None:
        signal = await page.wait_for_function(
            r"""([origin, challenge, login, resultHeading]) => {
                if (location.origin !== origin) return "SEARCH_WEB_REDIRECT";
                const visible = el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
                const text = document.body?.innerText || "";
                if (new RegExp(challenge, "i").test(document.title + " " + text)) return "SEARCH_WEB_CHALLENGE";
                if (/^\/(?:login|signin)\/?$/.test(location.pathname) || new RegExp(login, "i").test(text)) return "SEARCH_AUTH_REQUIRED";
                const headings = document.querySelectorAll('[role="dialog"][aria-modal="true"] h3');
                if (Array.from(headings).some(h => visible(h) && new RegExp(resultHeading).test(h.innerText.trim()))) return "dialog";
                if (/^\/s\/[\w-]+\/?$/.test(location.pathname)) {
                    if (text.includes("这条分享不存在或已经失效")) return "SEARCH_WEB_NO_VISIBLE_RESOURCES";
                    const buttons = Array.from(document.querySelectorAll("button")).filter(visible);
                    if (buttons.some(b => /^(?:解锁详情|(?:免费)?解锁并查看(?:\s*·\s*\d+\s*积分)?)$/.test(b.innerText.trim()))) return "restricted";
                }
                return false;
            }""",
            arg=[_ORIGIN, _CHALLENGE.pattern, _LOGIN.pattern, _VIEW_HEADING.pattern],
        )
        state = await signal.json_value()
        if state == "restricted":
            # The site's owned-detail and purchase buttons submit the same unlock operation.
            return None
        if state != "dialog":
            raise MediaWorkflowError(state, "Point115 did not display an accessible share")
        dialog = page.locator('[role="dialog"][aria-modal="true"]:visible').filter(has=page.get_by_role("heading", name=_VIEW_HEADING))
        rows = dialog.locator(".hd-paper:visible")
        links = rows.locator(_RESULT_LINKS).filter(has_text=re.compile(r"\S"))
        await links.or_(dialog.get_by_text(_EMPTY_VIEW)).first.wait_for(state="visible")
        await self._text(page)
        resources = []
        for row in await rows.all():
            codes = await row.locator('span:text-is("访问码"):visible + code').evaluate_all(_VISIBLE_TEXTS)
            password = codes[0] if len(codes) == 1 else None
            filenames = await row.locator("p[title]").evaluate_all(_VISIBLE_TEXTS)
            title = _resource_title(media_title, filenames, share_text)
            for value in await row.locator(_RESULT_LINKS).evaluate_all(_VISIBLE_TEXTS):
                if url := visible_resource_url(value):
                    resources.append((url, title, password))
        if not resources:
            raise MediaWorkflowError("SEARCH_WEB_NO_VISIBLE_RESOURCES", "Point115 view did not expose a supported resource")
        return resources

    async def _resources(self, page, card, query, attempt):
        await attempt()
        text = await self._navigate(page, card["url"])
        shares = page.locator("li.hd-share-card")
        count = await shares.count()
        if not count:
            if any(is_empty_search_notice(line) or line.strip().startswith(("暂无分享，", "该大包资源暂无分享数据，")) for line in text.splitlines()):
                return [], False
            raise MediaWorkflowError("SEARCH_WEB_NO_VISIBLE_RESOURCES", "Point115 detail has no recognized share cards")
        media_title = None
        resources, restricted = [], False
        for index in range(count):
            share = shares.nth(index)
            if not await share.evaluate(_VISIBLE):
                continue
            view = share.locator("button.share-main-action").and_(share.get_by_role("button", name="查看", exact=True))
            if await view.count() != 1 or not await view.is_visible():
                restricted = True
                continue
            if media_title is None:
                media_title = await self._detail_title(page, card["title"], query)
            share_text = await share.inner_text()
            await attempt()
            await view.click()
            viewed = await self._view_resources(page, media_title, share_text)
            if viewed is None:
                restricted = True
            else:
                resources.extend(viewed)
            if index + 1 < count:
                # Reopen the observed detail to discard this modal before inspecting another share.
                await attempt()
                await self._navigate(page, card["url"])
        return resources, restricted

    async def _collect_cards(
        self, run: _SearchRun, detail, query: SearchQuery, term: str, word: int, number: int, cards: list[dict], observed: int
    ) -> tuple[SourceOutcome | None, int]:
        """Read every not-yet-observed card on this result page; return a stop outcome and the observed count."""
        for index in range(observed, len(cards)):
            resources, locked = await self._resources(detail, cards[index], query, run.attempt)
            if locked:
                run.restriction = "SEARCH_WEB_ACCESS_RESTRICTED"
            provenance = ResourceProvenance("dian115", term, None, None, number, None)
            for url, title, password in resources:
                hit = await self.normalizer.normalize(url, title, password, query, provenance)
                if not run.hits.add(hit):
                    return run.outcome("SEARCH_HIT_BUDGET_EXCEEDED", truncated=True), observed
            observed = index + 1
            if run.progress:
                position = SearchPosition(keyword=word, page=number, observed=observed, cursor=_prefix(cards, observed))
                await run.progress.save(position, run.outcome())
        return None, observed

    async def _search_term(self, run: _SearchRun, page, detail, query: SearchQuery, terms: tuple[str, ...], word: int) -> SourceOutcome | None:
        """Walk the result pages of one search term; return an outcome only when discovery must stop."""
        saved = run.saved
        text = await self._navigate(page, run.entry)
        observed = saved.position.observed if word == saved.position.keyword else 0
        checked = observed == 0
        for number in range(1, self.config.max_pages + 1):
            cards = await self._cards(page)
            if not checked and len(cards) >= observed:
                if _prefix(cards, observed) != saved.position.cursor:
                    return run.outcome("SEARCH_WEB_RESULTS_CHANGED")
                checked = True
            if number > saved.position.page or word > saved.position.keyword or not saved.outcome.pages:
                run.pages += 1
            stopped, observed = await self._collect_cards(run, detail, query, terms[word], word, number, cards, observed)
            if stopped is not None:
                return stopped
            more = page.get_by_role("button", name="加载更多", exact=True)
            if not await more.count() or not await more.is_visible():
                if not checked:
                    return run.outcome("SEARCH_WEB_RESULTS_CHANGED")
                if not cards and not any(is_empty_search_notice(line) for line in text.splitlines()):
                    return run.outcome("SEARCH_WEB_NO_VISIBLE_RESOURCES")
                break
            if number == self.config.max_pages:
                return run.outcome("SEARCH_BUDGET_EXCEEDED", truncated=True)
            await run.attempt()
            previous_count = await page.locator("a.ed-tile[href]").count()
            await more.click()
            await page.wait_for_function(
                """count => document.querySelectorAll('a.ed-tile[href]').length > count ||
                document.body.innerText.includes('已经到底了')""",
                arg=previous_count,
            )
            text = await self._text(page)
        return None

    async def _search_terms(self, run: _SearchRun, page, detail, query: SearchQuery, terms: tuple[str, ...]) -> SourceOutcome | None:
        for word in range(run.saved.position.keyword, min(len(terms), self.config.max_keywords)):
            await run.attempt()
            run.entry = public_search_url("dian115", terms[word])
            stopped = await self._search_term(run, page, detail, query, terms, word)
            if stopped is not None:
                return stopped
            if run.progress:
                await run.progress.save(SearchPosition(keyword=word + 1), run.outcome(), done=word + 1 == len(terms))
        return None

    async def discover_pages(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int, progress: PageProgress | None) -> SourceOutcome:
        terms = tuple(dict.fromkeys(word for term in keywords or (query.title,) if (word := public_search_term(term))))
        saved = resume_stream(progress, "dian115")
        run = _SearchRun(saved, SourceHits(query, self.config.max_hits, saved.outcome.hits), progress, public_search_url("dian115", terms[0] if terms else ""))
        if not terms:
            return run.outcome("SEARCH_WEB_QUERY_REQUIRED")
        if saved.done or saved.position.keyword >= len(terms):
            return saved.outcome
        remaining = (deadline_ms - wall_time_ms()) / 1000
        if remaining <= 0:
            return run.outcome("SEARCH_BUDGET_EXCEEDED", truncated=True)
        timeout = min(remaining, self.config.request_timeout_seconds)
        try:
            await run.attempt()
            async with asyncio.timeout(remaining), self.page_factory(run.entry, timeout) as page:
                page.set_default_timeout(timeout * 1000)
                detail = await page.context.new_page()
                detail.set_default_timeout(timeout * 1000)
                try:
                    stopped = await self._search_terms(run, page, detail, query, terms)
                    if stopped is not None:
                        return stopped
                finally:
                    await detail.close()
        except (TimeoutError, BrowserTimeout):
            return run.outcome("SEARCH_SOURCE_TIMEOUT", truncated=True)
        except MediaWorkflowError as exc:
            return run.outcome(exc.code)
        except (BrowserError, OSError):
            return run.outcome("SEARCH_WEB_NETWORK_UNAVAILABLE")
        if len(terms) > self.config.max_keywords:
            return run.outcome("SEARCH_BUDGET_EXCEEDED", truncated=True)
        return run.outcome()
