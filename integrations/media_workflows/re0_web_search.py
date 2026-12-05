"""Read public re0 pages in an operator-prepared, ordinary Chrome profile."""

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from playwright.async_api import Error as BrowserError
from playwright.async_api import TimeoutError as BrowserTimeout
from playwright.async_api import async_playwright

from core.runtime_env import get_web_access_session_root
from domain.media_workflows.errors import MediaWorkflowError
from integrations.hdhive.urls import parse_hdhive_url
from integrations.media_workflows.site_web_search import (
    _HTML_TYPES,
    _LOGIN_PATH,
    _MAX_HTML_BYTES,
    _NO_VISIBLE_RESOURCES,
    SiteWebSource,
    _access_status,
    _document_status,
    _page_status,
    _PublicPage,
    _resource_links,
)
from services.media_workflows.search.site_links import is_empty_search_notice

_ORIGIN = "https://re0.me"
_PROFILE_LOCK = asyncio.Lock()
_DOM_READY = r"""origin => {
    if (location.origin !== origin || !document.body) return location.origin !== origin;
    const main = document.querySelector('main, [role="main"]') || document.body;
    const text = main.innerText || '';
    if (/just a moment|verify (that )?you are human|checking your browser|请完成人机验证/i.test(document.title + ' ' + text)) return true;
    const visible = el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
    if ([main, ...main.querySelectorAll('[aria-busy=true]')].some(el => el.getAttribute('aria-busy') === 'true' && visible(el))) return false;
    return Array.from(main.querySelectorAll('a[href]')).some(el => visible(el) &&
        !el.closest('nav, footer, aside, form, [role=navigation]') &&
        (/^\/(movie|tv|resource)\//.test(el.getAttribute('href')) || /^https?:\/\/|^magnet:/i.test(el.getAttribute('href')))) ||
        /magnet:\?|https?:\/\/|未找到|没有找到|暂无|no (search )?results|请先登录|需要登录|登录后|付费|支付|购买|解锁|会员|sign in|payment/i.test(text);
}"""

_VISIBLE_DOM = """maxBytes => {
    const title = document.createElement('title');
    title.textContent = document.title;
    const refresh = document.head?.querySelector('meta[http-equiv=refresh i]') ? '<meta http-equiv="refresh">' : '';
    const original = document.body;
    if (!original) return {html: title.outerHTML + refresh, busy: true};
    const live = original.querySelectorAll('*');
    if (live.length > maxBytes / 8) return null;
    const copy = original.cloneNode(true);
    const twins = copy.querySelectorAll('*');
    const keep = new Set(['href', 'id', 'class', 'role', 'type', 'open']);
    const skip = 'script, style, link, template, noscript, iframe, object, embed, canvas, [hidden], [inert], [aria-hidden=true i], input[type=hidden i]';
    for (let index = 0; index < live.length; index++) {
        const el = live[index], twin = twins[index];
        const style = getComputedStyle(el);
        if (el.matches(skip) || (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) &&
            !(style.display === 'contents' && style.opacity !== '0' && style.visibility === 'visible'))) {
            twin.remove();
        } else {
            for (const attr of twin.getAttributeNames()) if (!keep.has(attr)) twin.removeAttribute(attr);
        }
    }
    for (const attr of copy.getAttributeNames()) copy.removeAttribute(attr);
    const html = title.outerHTML + refresh + copy.outerHTML;
    if (new TextEncoder().encode(html).length > maxBytes) return null;
    const main = original.querySelector('main, [role="main"]') || original;
    const busy = [main, ...main.querySelectorAll('[aria-busy=true i]')].some(el =>
        el.matches('[aria-busy=true i]') && el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}));
    return {html, busy};
}"""


def re0_browser_profile() -> Path | None:
    root = get_web_access_session_root()
    return root / "re0-chrome" if root else None


def _same_origin(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc == "re0.me"


@asynccontextmanager
async def open_re0_page(profile: Path, timeout: float, *, read_only: bool = False):
    if profile.is_symlink():
        raise MediaWorkflowError("SEARCH_WEB_BROWSER_PROFILE_INVALID", "re0 Chrome requires its own profile directory")
    async with _PROFILE_LOCK, async_playwright() as playwright:
        try:
            context = await playwright.chromium.launch_persistent_context(
                profile, channel="chrome", headless=False, timeout=max(1, int(timeout * 1000)), service_workers="block" if read_only else "allow"
            )
        except BrowserTimeout:
            raise TimeoutError from None
        except BrowserError as exc:
            locked = any(
                marker in str(exc).casefold()
                for marker in (
                    "processsingleton",
                    "singletonlock",
                    "profile is in use",
                    "profile appears to be in use",
                    "user data directory is already in use",
                    "opening in existing browser session",
                )
            )
            code = "SEARCH_WEB_BROWSER_PROFILE_BUSY" if locked else "SEARCH_WEB_NETWORK_UNAVAILABLE"
            raise MediaWorkflowError(code, "re0 Chrome profile could not be opened") from None
        try:
            if read_only:
                await context.route("**/*", _read_only_request)
            yield await context.new_page()
        finally:
            await context.close()


async def _visible_snapshot(page, max_bytes: int) -> tuple[bytes, bool]:
    snapshot = await page.evaluate(_VISIBLE_DOM, max_bytes)
    if snapshot is None:
        raise MediaWorkflowError("SEARCH_RESPONSE_TOO_LARGE", "Rendered re0 page exceeds its size budget")
    return snapshot["html"].encode(), snapshot["busy"]


async def _read_only_request(route) -> None:
    request = route.request
    if request.method not in {"GET", "HEAD"} or (request.is_navigation_request() and not _same_origin(request.url)):
        await route.abort()
    else:
        await route.fallback()


async def verify_re0_public_page(page, status_code: int | None, content_type: str, cf_mitigated: str = "") -> None:
    if not _same_origin(page.url):
        raise MediaWorkflowError("SEARCH_WEB_REDIRECT", "re0 opened a different website")
    if cf_mitigated.casefold() == "challenge":
        raise MediaWorkflowError("SEARCH_WEB_CHALLENGE", "re0 requires human verification")
    html, busy = await _visible_snapshot(page, _MAX_HTML_BYTES)
    document = BeautifulSoup(html, "html.parser")
    content = document.select_one("main, [role=main]") or document.body or document
    status = _document_status(document, content) or _access_status(content)
    if status:
        raise MediaWorkflowError(status[1], "re0 did not show a public search page")
    if _LOGIN_PATH.search(urlsplit(page.url).path):
        raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "re0 requires login")
    if status_code != 200:
        raise MediaWorkflowError("SEARCH_WEB_HTTP_ERROR", "re0's public search did not return HTTP 200")
    if content_type.split(";", 1)[0].strip().lower() not in _HTML_TYPES:
        raise MediaWorkflowError("SEARCH_SCHEMA_UNSUPPORTED", "re0's public search did not return an HTML page")
    for node in content.select("nav, [role=navigation], footer, aside, form, head"):
        if node.parent is not None:
            node.decompose()
    has_results = (
        Re0WebSource._detail_links(content) or next(_resource_links(content), None) or any(is_empty_search_notice(text) for text in content.stripped_strings)
    )
    if busy or urlsplit(page.url).path.rstrip("/") != "/search" or not has_results:
        raise MediaWorkflowError("SEARCH_WEB_VISIBILITY_UNVERIFIED", "re0 did not show a public search page")


class Re0WebSource(SiteWebSource):
    def __init__(self, config, normalizer, *, fetch=None):
        super().__init__("re0", config, normalizer, fetch=fetch)

    @staticmethod
    def _detail_links(content):
        links = []
        for node in content.select("a[href]"):
            try:
                target = parse_hdhive_url(urljoin(_ORIGIN, node["href"]))
            except ValueError:
                continue
            if target and _same_origin(target.url) and (node.get_text(strip=True) or node.find(("img", "svg"))):
                links.append(target.url)
        return tuple(dict.fromkeys(links))

    async def _navigate(self, browser_page, url, attempt):
        await attempt()
        response = await browser_page.goto(url, wait_until="domcontentloaded")
        response_headers = response.headers if response is not None else {}
        headers = {name: response_headers[name] for name in ("content-type", "cf-mitigated", "retry-after") if name in response_headers}
        status = response.status if response is not None else 503
        snapshot = httpx.Response(status, headers=headers)
        if not _same_origin(browser_page.url):
            return ("unsupported", "SEARCH_WEB_REDIRECT"), snapshot
        if denied := _page_status(snapshot):
            return denied, snapshot
        if _LOGIN_PATH.search(urlsplit(browser_page.url).path):
            return ("not_configured", "SEARCH_AUTH_REQUIRED"), snapshot
        if headers.get("content-type", "").split(";", 1)[0].strip().lower() not in _HTML_TYPES:
            return ("unsupported", "SEARCH_SCHEMA_UNSUPPORTED"), snapshot
        loading = False
        if status == 200:
            try:
                await browser_page.wait_for_function(_DOM_READY, arg=_ORIGIN, timeout=1500)
            except BrowserTimeout:
                loading = True
        if not _same_origin(browser_page.url):
            return ("unsupported", "SEARCH_WEB_REDIRECT"), snapshot
        if _LOGIN_PATH.search(urlsplit(browser_page.url).path):
            return ("not_configured", "SEARCH_AUTH_REQUIRED"), snapshot
        headers["content-type"] = "text/html; charset=utf-8"
        html, busy = await _visible_snapshot(browser_page, self._max_bytes)
        snapshot = httpx.Response(status, headers=headers, content=html)
        page = await asyncio.to_thread(self._parse_page, snapshot)
        if isinstance(page, _PublicPage) and (busy or (loading and page.restriction == ("unsupported", _NO_VISIBLE_RESOURCES) and not page.detail_links)):
            return ("unsupported", "SEARCH_WEB_VISIBILITY_UNVERIFIED"), snapshot
        return page, snapshot

    async def _read_page(self, url, timeout, attempt):
        profile = re0_browser_profile()
        if profile is None or not (profile / "Local State").is_file():
            return await super()._read_page(url, timeout, attempt)
        pending = deque([url])
        queued = {url}
        resources = []
        try:
            async with open_re0_page(profile, timeout, read_only=True) as browser_page:
                for _ in range(self.config.max_pages):
                    if not pending:
                        break
                    current = pending.popleft()
                    page, snapshot = await self._navigate(browser_page, current, attempt)
                    if isinstance(page, tuple):
                        return (_PublicPage(tuple(resources), page) if resources else page), snapshot
                    resources.extend(page.resources)
                    if page.restriction and page.restriction[1] != _NO_VISIBLE_RESOURCES:
                        return _PublicPage(tuple(resources), page.restriction), snapshot
                    if current == url:
                        nested = page.detail_links
                    elif urlsplit(current).path.startswith(("/movie/", "/tv/")):
                        nested = tuple(link for link in page.detail_links if urlsplit(link).path.startswith("/resource/"))
                    else:
                        nested = ()
                    unvisited = [link for link in nested if link not in queued]
                    queued.update(unvisited)
                    pending.extendleft(reversed(unvisited))
        except BrowserTimeout:
            raise TimeoutError from None
        except BrowserError:
            raise MediaWorkflowError("SEARCH_WEB_NETWORK_UNAVAILABLE", "re0 Chrome page could not be read") from None
        if pending:
            return _PublicPage(tuple(resources), ("partial", "SEARCH_BUDGET_EXCEEDED"), truncated=True), snapshot
        if resources:
            return _PublicPage(tuple(resources), None), snapshot
        return page, snapshot
