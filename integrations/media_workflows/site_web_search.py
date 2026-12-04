"""Read-only discovery from public search-page HTML."""

import asyncio
import re
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from itertools import chain, takewhile
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup, NavigableString, Tag

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceProvenance, SearchQuery, SourceOutcome
from integrations.media_workflows.rate_limit import retry_after_at_ms
from ports.media_workflows.search import PagedSearchSource, PageProgress, SearchPosition, resume_stream
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.coordinator import SourceHits
from services.media_workflows.search.normalizer import ResourceNormalizer, classify_resource, clean_title
from services.media_workflows.search.site_links import PUBLIC_SEARCH_PAGES as _SEARCH_PAGES
from services.media_workflows.search.site_links import is_empty_search_notice, public_search_term, public_search_url
from services.media_workflows.stores.events import wall_time_ms

_SEARCH_HOSTS = frozenset(urlsplit(url).hostname for url, _, _ in _SEARCH_PAGES.values())
_MAX_HTML_BYTES = 1_048_576
_HTML_TYPES = {"text/html", "application/xhtml+xml"}
_NO_VISIBLE_RESOURCES = "SEARCH_WEB_NO_VISIBLE_RESOURCES"
_CHALLENGE = "SEARCH_WEB_CHALLENGE"
_AUTH_REQUIRED = "SEARCH_AUTH_REQUIRED"
_ACCESS_RESTRICTED = "SEARCH_WEB_ACCESS_RESTRICTED"
_VISIBILITY_UNVERIFIED = "SEARCH_WEB_VISIBILITY_UNVERIFIED"
_LOGIN_PATH = re.compile(r"/(?:login|signin|sign-in|log-in|register)(?:/|$)", re.I)
_LOGIN_TEXT = re.compile(
    r"(?:请先|必须|需要)(?:登录|登陆|注册)|(?:登录|登陆|注册)后(?:才|方)?(?:可|继续|搜索|访问|解锁|下载)|"
    r"(?:log\s*in|sign\s*in) to (?:continue|view|search|access)",
    re.I,
)
_RESTRICTED_TEXT = re.compile(
    r"会员等级|用户等级不足|权限不足|会员专享|付费后|(?:需|请)(?:支付|购买|解锁)|(?:消耗|扣除|支付)积分|"
    r"(?:membership|subscription|payment) required|upgrade (?:your|to)|members only",
    re.I,
)
_VERIFY_TEXT = re.compile(r"verify (?:that )?you are human|checking your browser|确认您是人类|请完成人机验证", re.I)
_HAN_SPACES = re.compile(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])")
_HIDDEN = (
    "script, style, template, noscript, iframe, object, embed, canvas, [hidden], [inert], [aria-hidden=true i], input[type=hidden i], "
    ".hidden, .d-none, .sr-only, .visually-hidden, dialog:not([open]), details:not([open]), [popover]"
)
_HIDING = r"(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)|opacity\s*:\s*0(?:\.0+)?|content-visibility\s*:\s*hidden)"
_HIDDEN_STYLE = re.compile(rf"(?:^|;)\s*{_HIDING}(?=\s*(?:!|;|$))", re.I)
_SIMPLE_SELECTOR = r"[.#]?[a-z_][\w-]*"
_HIDE_RULE = re.compile(rf"({_SIMPLE_SELECTOR}(?:\s*,\s*{_SIMPLE_SELECTOR})*)\s*\{{\s*{_HIDING}\s*(?:!\s*important)?\s*;?\s*\}}\s*", re.I | re.ASCII)
_URL = re.compile(r"(?:https?://|magnet:\?)[^\s<>\"']+", re.I)
_TRAILING_PUNCTUATION = "，。；）】）》,;)]}"
_PASSWORD = re.compile(r"(?:提取码|访问码|密码|pwd|password|access code)\s*[:：=]\s*([A-Za-z0-9_-]{2,24})\b", re.I)
_LINK_LABEL = re.compile(r"^(?:(?:115|夸克|百度|UC|阿里)?(?:网盘|云盘)|下载|打开|查看|磁力|(?:资源|分享)?链接|link|download|magnet)[:：]?$", re.I)
_BLOCKS = frozenset({"article", "div", "li", "p", "section", "td", "tr"})
_CARDS = frozenset({"article", "li", "tr"})
_HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
_SHARE_PATH = re.compile(r"/s/[^/]+/?")
_189_PATH = re.compile(r"/t/[^/]+/?")

FetchPage = Callable[[str, float], Awaitable[httpx.Response]]
PageAttempt = Callable[[], Awaitable[None]]
VisibleResource = tuple[str, str, str | None]


def _page_status(response: httpx.Response) -> tuple[str, str] | None:
    if response.headers.get("cf-mitigated", "").casefold() == "challenge":
        return "unsupported", _CHALLENGE
    if response.status_code == 429:
        return "failed", "PROVIDER_RATE_LIMITED"
    if response.status_code == 401:
        return "not_configured", _AUTH_REQUIRED
    if response.status_code == 402:
        return "unsupported", _ACCESS_RESTRICTED
    if 300 <= response.status_code < 400:
        try:
            location = urlsplit(response.headers.get("location", ""))
            local = not location.netloc or location.hostname in _SEARCH_HOSTS
            login = local and _LOGIN_PATH.search(location.path)
        except ValueError:
            login = None
        return ("not_configured", _AUTH_REQUIRED) if login else ("unsupported", "SEARCH_WEB_REDIRECT")
    if response.status_code not in {200, 403, 503}:
        return "failed", "SEARCH_WEB_HTTP_ERROR"
    return None


def _document_status(document: BeautifulSoup, content: Tag) -> tuple[str, str] | None:
    title = document.title.get_text(" ", strip=True).casefold() if document.title else ""
    text = _HAN_SPACES.sub("", content.get_text(" ", strip=True))
    if (
        "attention required! | cloudflare" in title
        or title.rstrip(".") == "just a moment"
        or "sorry, you have been blocked" in text.casefold()
        or document.select_one("#challenge-form, #cf-challenge-running, .g-recaptcha, .h-captcha, .cf-turnstile")
        or _VERIFY_TEXT.search(text)
    ):
        return "unsupported", _CHALLENGE
    if document.select_one("meta[http-equiv=refresh i]"):
        return "unsupported", "SEARCH_WEB_REDIRECT"
    return None


def _access_status(content: Tag) -> tuple[str, str] | None:
    text = _HAN_SPACES.sub("", content.get_text(" ", strip=True))
    if content.select_one("form input[type=password i]") or _LOGIN_TEXT.search(text):
        return "not_configured", _AUTH_REQUIRED
    if _RESTRICTED_TEXT.search(text):
        return "unsupported", _ACCESS_RESTRICTED
    return None


def _apply_hide_rules(document: BeautifulSoup) -> bool:
    if document.select_one("link[rel~=stylesheet i]"):
        return False
    selectors: set[str] = set()
    for style in document.find_all("style"):
        css = style.get_text().strip()
        pos = 0
        while pos < len(css):
            rule = _HIDE_RULE.match(css, pos)
            if rule is None:
                return False
            selectors.update(selector.strip() for selector in rule[1].split(","))
            if len(selectors) > 64:
                return False
            pos = rule.end()
    if selectors:
        for node in document.select(",".join(sorted(selectors))):
            if node.parent is not None:
                node.decompose()
    return True


def _visible_document(content: bytes, encoding: str | None) -> tuple[BeautifulSoup, bool]:
    document = BeautifulSoup(content, "html.parser", from_encoding=encoding)
    visibility_known = _apply_hide_rules(document)
    for node in document.select(_HIDDEN):
        if node.parent is not None:
            node.decompose()
    for node in document.select("[style]"):
        if node.parent is None:
            continue
        style = node["style"].strip()
        if _HIDDEN_STYLE.search(style):
            node.decompose()
        elif style:
            visibility_known = False
    return document, visibility_known


@dataclass(frozen=True, slots=True)
class _VisibleLink:
    url: str
    label: str
    block: Tag
    card: Tag


@dataclass(frozen=True, slots=True)
class _PublicPage:
    resources: tuple[VisibleResource, ...]
    restriction: tuple[str, str] | None
    detail_links: tuple[str, ...] = ()
    truncated: bool = False


def _heading(card: Tag) -> Tag | None:
    heading = card.find(_HEADINGS, recursive=False)
    if heading is None and (header := card.find("header", recursive=False)):
        heading = header.find(_HEADINGS)
    return heading


def _prune_restricted_cards(content: Tag) -> tuple[str, str] | None:
    restriction = _access_status(content)
    if restriction:
        # A standalone access notice can govern every result. Only isolate a gate inside a repeating result-card structure.
        groups: dict[tuple[int, str], list[Tag]] = defaultdict(list)
        for node in content.find_all(("article", "li", "tr", "section", "div")):
            if node.get("role") not in ("alert", "alertdialog", "dialog", "status") and _heading(node) is not None:
                groups[id(node.parent), node.name].append(node)
        for siblings in groups.values():
            if len(siblings) > 1:
                for card in siblings:
                    if card.parent is not None and _access_status(card):
                        card.decompose()
    return restriction


def visible_resource_url(url: str) -> str | None:
    if url.startswith("//"):
        url = "https:" + url
    if any(char.isspace() for char in url):
        return None
    try:
        kind, provider, _, _ = classify_resource(url)
    except MediaWorkflowError:
        return None
    if kind == "share":
        path = urlsplit(url).path
        if not (_SHARE_PATH.fullmatch(path) or provider == "cloud189" and _189_PATH.fullmatch(path) or provider == "aliyun"):
            return None
    return url


def _visible_link(
    url: str,
    label: str,
    node: Tag,
    content: Tag,
    heading_for: Callable[[Tag], Tag | None],
) -> _VisibleLink | None:
    if not (url := visible_resource_url(url)):
        return None
    ancestors = tuple(takewhile(lambda parent: parent is not content, chain((node,), node.parents)))
    block = next((parent for parent in ancestors if parent.name in _BLOCKS), node)
    card = next((parent for parent in ancestors if parent.name in _CARDS or parent.name in _BLOCKS and heading_for(parent)), block)
    return _VisibleLink(url, label, block, card)


def _visible_links(content: Tag, heading_for: Callable[[Tag], Tag | None]) -> list[_VisibleLink]:
    """Collect visible anchors and bare URLs in document order."""
    links: list[_VisibleLink] = []
    for node in content.descendants:
        if isinstance(node, Tag) and node.name == "a" and isinstance(href := node.get("href"), str):
            label = node.get_text(" ", strip=True)
            if label or node.find(("img", "svg")):
                if link := _visible_link(href.strip(), label, node, content, heading_for):
                    links.append(link)
        elif type(node) is NavigableString and node.parent is not None and node.find_parent(("a", "svg")) is None:
            for match in _URL.finditer(node):
                url = match.group().rstrip(_TRAILING_PUNCTUATION)
                if link := _visible_link(url, str(node), node.parent, content, heading_for):
                    links.append(link)
    return links


def _resource_links(content: Tag) -> Iterator[VisibleResource]:
    headings: dict[int, Tag | None] = {}

    def heading_for(card: Tag) -> Tag | None:
        identity = id(card)
        if identity not in headings:
            headings[identity] = _heading(card) if card is not content else None
        return headings[identity]

    links = _visible_links(content, heading_for)
    scoped_urls: dict[int, set[str]] = defaultdict(set)
    for link in links:
        scoped_urls[id(link.block)].add(link.url)
        scoped_urls[id(link.card)].add(link.url)
    for link in links:
        heading = heading_for(link.card)
        label = heading.get_text(" ", strip=True) if heading else link.label
        title = clean_title(_PASSWORD.sub("", label)).strip(" :：|-")
        if _LINK_LABEL.fullmatch(title):
            title = ""
        password = _password(link.label)
        for scope in (link.block, link.card):
            if password is None and scope is not content and len(scoped_urls[id(scope)]) == 1:
                password = _password(scope.get_text(" ", strip=True))
        yield link.url, title, password


def _password(text: str) -> str | None:
    values = set(_PASSWORD.findall(text))
    return values.pop() if len(values) == 1 else None


class _SiteRun:
    """Counters and resume state shared by one public search-page discovery run."""

    def __init__(self, source_id: str, saved, hits: SourceHits, progress: PageProgress | None, user_entry_url: str) -> None:
        self.source_id, self.saved, self.hits, self.progress = source_id, saved, hits, progress
        self.requests, self.pages = saved.outcome.requests, saved.outcome.pages
        self.user_entry_url = user_entry_url

    def outcome(self, status: str, code: str | None = None, *, truncated: bool = False, retry_at_ms: int | None = None) -> SourceOutcome:
        visible_hits = self.hits.values()
        truncated |= self.saved.outcome.truncated or self.hits.clipped_rejections
        return SourceOutcome(
            self.source_id,
            "partial" if visible_hits and (code or truncated) else status,
            visible_hits,
            self.requests,
            self.pages,
            truncated,
            code,
            retry_at_ms,
            {},
            user_entry_url=self.user_entry_url,
        )

    async def attempt(self) -> None:
        if self.progress:
            await self.progress.attempt()
        self.requests += 1


class SiteWebSource(PagedSearchSource):
    def __init__(self, source_id: str, config: SearchConfig, normalizer: ResourceNormalizer, *, fetch: FetchPage | None = None) -> None:
        if source_id not in _SEARCH_PAGES:
            raise ValueError("unsupported public search source")
        self.source_id = source_id
        self.config = config
        self.normalizer = normalizer
        self.fetch = fetch if fetch is not None else self._fetch_page
        self._max_bytes = min(config.max_result_bytes, _MAX_HTML_BYTES)

    async def unlock_ready(self) -> bool:
        return False

    async def _read_page(self, url: str, timeout: float, attempt: PageAttempt) -> tuple[_PublicPage | tuple[str, str], httpx.Response]:
        await attempt()
        response = await self.fetch(url, timeout)
        return await asyncio.to_thread(self._parse_page, response), response

    async def _fetch_page(self, url: str, timeout: float) -> httpx.Response:
        headers = {"Accept": "text/html, application/xhtml+xml", "Accept-Encoding": "identity"}
        async with httpx.AsyncClient(timeout=timeout, headers=headers, trust_env=False, follow_redirects=False) as client:
            async with client.stream("GET", url) as response:
                if _page_status(response) is not None:
                    return httpx.Response(response.status_code, headers=response.headers)
                if response.headers.get("content-encoding", "identity").casefold() != "identity":
                    raise MediaWorkflowError("SEARCH_SCHEMA_UNSUPPORTED", "Public search returned an unexpected content encoding")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > self._max_bytes:
                        raise MediaWorkflowError("SEARCH_RESPONSE_TOO_LARGE", "Public search page exceeds its size budget")
                    body.extend(chunk)
                return httpx.Response(response.status_code, headers=response.headers, content=bytes(body))

    def _parse_page(self, response: httpx.Response) -> tuple[str, str] | _PublicPage:
        if error := _page_status(response):
            return error
        if len(response.content) > self._max_bytes:
            return "failed", "SEARCH_RESPONSE_TOO_LARGE"
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type not in _HTML_TYPES:
            return "unsupported", "SEARCH_SCHEMA_UNSUPPORTED"
        document, visibility_known = _visible_document(response.content, response.charset_encoding)
        content = document.select_one("main, [role=main]") or document.body or document
        if error := _document_status(document, content):
            return error
        if not visibility_known:
            return "unsupported", _VISIBILITY_UNVERIFIED
        restriction = _prune_restricted_cards(content)
        if restriction and (global_restriction := _access_status(content)):
            return global_restriction
        if response.status_code != 200:
            return restriction or ("failed", "SEARCH_WEB_HTTP_ERROR")
        for node in content.select("nav, [role=navigation], footer, aside, form, head"):
            if node.parent is not None:
                node.decompose()
        resources = tuple(_resource_links(content))
        if not resources and restriction is None and not any(is_empty_search_notice(text) for text in content.stripped_strings):
            restriction = ("unsupported", _NO_VISIBLE_RESOURCES)
        return _PublicPage(resources, restriction, self._detail_links(content))

    def _detail_links(self, content: Tag) -> tuple[str, ...]:
        return ()

    async def _read_term(self, run: _SiteRun, term: str, deadline_ms: int):
        """Return (stop outcome, parsed page, response) for one search term."""
        remaining = (deadline_ms - wall_time_ms()) / 1000
        if remaining <= 0:
            return run.outcome("partial", "SEARCH_BUDGET_EXCEEDED", truncated=True), None, None
        timeout = min(remaining, self.config.request_timeout_seconds)
        try:
            async with asyncio.timeout(timeout):
                run.user_entry_url = public_search_url(self.source_id, term)
                page, response = await self._read_page(run.user_entry_url, timeout, run.attempt)
        except (TimeoutError, httpx.TimeoutException):
            return run.outcome("failed", "SEARCH_SOURCE_TIMEOUT", truncated=True), None, None
        except httpx.HTTPError:
            return run.outcome("failed", "SEARCH_WEB_NETWORK_UNAVAILABLE"), None, None
        except MediaWorkflowError as exc:
            status = "failed" if exc.code == "SEARCH_RESPONSE_TOO_LARGE" else "unsupported"
            return run.outcome(status, exc.code), None, None
        if isinstance(page, tuple):
            return run.outcome(*page, retry_at_ms=retry_after_at_ms(response, wall_time_ms())), None, None
        return None, page, response

    async def _add_resources(self, run: _SiteRun, page: _PublicPage, query: SearchQuery, term: str, deadline_ms: int) -> SourceOutcome | None:
        """Normalize the resources of one result page; return an outcome only when discovery must stop."""
        provenance = ResourceProvenance(self.source_id, term, None, None, 1, None)
        for url, title, password in page.resources:
            remaining = (deadline_ms - wall_time_ms()) / 1000
            if remaining <= 0:
                return run.outcome("partial", "SEARCH_BUDGET_EXCEEDED", truncated=True)
            try:
                async with asyncio.timeout(remaining):
                    hit = await self.normalizer.normalize(url, title, password, query, provenance)
            except TimeoutError:
                return run.outcome("partial", "SEARCH_BUDGET_EXCEEDED", truncated=True)
            except MediaWorkflowError as exc:
                return run.outcome("failed", exc.code)
            if not run.hits.add(hit):
                return run.outcome("partial", "SEARCH_HIT_BUDGET_EXCEEDED", truncated=True)
        return None

    async def discover_pages(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int, progress: PageProgress | None) -> SourceOutcome:
        terms = tuple(dict.fromkeys(word for term in keywords or (query.title,) if (word := public_search_term(term))))
        saved = resume_stream(progress, self.source_id)
        user_entry_url = saved.outcome.user_entry_url or public_search_url(self.source_id, terms[0] if terms else "")
        run = _SiteRun(self.source_id, saved, SourceHits(query, self.config.max_hits, saved.outcome.hits), progress, user_entry_url)
        if not terms:
            return run.outcome("unsupported", "SEARCH_WEB_QUERY_REQUIRED")
        for word in range(saved.position.keyword, min(len(terms), self.config.max_keywords)):
            term = terms[word]
            stop, page, response = await self._read_term(run, term, deadline_ms)
            if stop is not None:
                return stop
            run.pages += 1
            stop = await self._add_resources(run, page, query, term, deadline_ms)
            if stop is not None:
                return stop
            if page.restriction:
                return run.outcome(*page.restriction, truncated=page.truncated, retry_at_ms=retry_after_at_ms(response, wall_time_ms()))
            if progress:
                await progress.save(SearchPosition(keyword=word + 1), run.outcome("success"))
        if len(terms) > self.config.max_keywords:
            return run.outcome("partial", "SEARCH_BUDGET_EXCEEDED", truncated=True)
        return run.outcome("success")
