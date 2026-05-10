from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional
from urllib.parse import urlparse

from core.env_utils import env_str
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from crawler.models.types import Candidate, Item
from crawler.pipeline.detail_trace import record_detail_fetch_attempt
from crawler.utils.anti_bot import extract_magnets
from crawler.utils.host_rate_limiter import HostRateLimiter, HostRatePolicy
from crawler.utils.media import choose_cover_and_gallery
from crawler.utils.time_parse import parse_date_only
from web_access.models import PageRequest
from web_access.service import get_or_create_page_service

try:
    from bs4 import BeautifulSoup  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    BeautifulSoup = None  # type: ignore


biz = get_biz_logger(__name__)


def _require_bs4() -> None:
    if BeautifulSoup is None:
        raise ConfigurationError("Missing optional dependency: bs4 (beautifulsoup4)")


def _parse_date(s: str) -> str:
    return parse_date_only(s, now=datetime.now())


class X1080xPlugin:
    """x1080x (agaghhh) crawler plugin."""

    name = "x1080x"
    prefer_queue = "http"
    prefer_detail_queue = "http"

    def __init__(self, ctx: dict[str, Any]):
        self._ctx = ctx

        base = ctx.get("x1080x_base_url") or ctx.get("x1080x_domain") or env_str("CRAWLER_X1080X_BASE_URL", "") or "https://agaghhh.cc"
        self.base_url = str(base or "").strip().rstrip("/")

        raw_fid = ctx.get("x1080x_fid") or env_str("CRAWLER_X1080X_FID", "244")
        try:
            self.fid = int(raw_fid)
        except Exception:
            self.fid = 244

        self.page_limit = int(ctx.get("x1080x_page_limit") or env_str("CRAWLER_X1080X_PAGE_LIMIT", "9"))

        self.section_map: dict[str, int] = {}
        raw_map = ctx.get("x1080x_section_map")
        if isinstance(raw_map, dict) and raw_map:
            for k, v in raw_map.items():
                try:
                    self.section_map[str(k).strip()] = int(v)
                except Exception:
                    continue
        if not self.section_map:
            raw = env_str("CRAWLER_X1080X_SECTION_MAP", "").strip()
            mp: dict[str, int] = {}
            for part in [p.strip() for p in raw.split(",") if p.strip()]:
                if ":" in part:
                    k, v = part.split(":", 1)
                    try:
                        mp[k.strip()] = int(v.strip())
                    except Exception:
                        continue
            if not mp:
                mp = {
                    "中文字幕": 5479,
                    "有码HD": 5206,
                    "无码HD": 5207,
                    "FC2HD": 5208,
                }
            self.section_map = mp

        pol = HostRatePolicy(
            min_delay_s=float(ctx.get("crawler_min_delay_s") or 1.6),
            max_delay_s=float(ctx.get("crawler_max_delay_s") or 3.8),
            burst_every=int(ctx.get("crawler_burst_every") or 8),
            burst_rest_range_s=(
                float(ctx.get("crawler_burst_rest_min_s") or 5.0),
                float(ctx.get("crawler_burst_rest_max_s") or 10.0),
            ),
        )
        self.limiter = HostRateLimiter(pol)
        self._last_fetch_meta: dict[str, Any] = {}

    def _section_typeid(self, section: str) -> Optional[int]:
        section = (section or "").strip()
        if not section:
            return None
        v = self.section_map.get(section)
        return int(v) if v is not None else None

    def _forum_url(self, *, page: int, typeid: int | None = None) -> str:
        url = f"{self.base_url}/forum.php?mod=forumdisplay&fid={self.fid}&page={page}"
        if typeid:
            url += f"&filter=typeid&typeid={int(typeid)}"
        return url

    def _archiver_url(self, tid: str) -> str:
        return f"{self.base_url}/forum.php?archiver=1&mod=viewthread&tid={tid}"

    def _detail_url(self, tid: str) -> str:
        return f"{self.base_url}/forum.php?mod=viewthread&tid={tid}"

    def _purpose_and_wait_selector(self, url: str) -> tuple[str, str]:
        low = str(url or "").lower()
        if "forumdisplay" in low:
            return "list", "div#threadlist, li[id^='normalthread_'], table#threadlisttableid"
        if "viewthread" in low or "thread-" in low:
            return "detail", "body"
        return "page", "body"

    def _page_session_key(self, url: str) -> str:
        host = (urlparse(url).hostname or "").strip().lower() or "unknown"
        return f"{self.name}:{host}"

    async def _fetch_html_with_meta(
        self,
        ctx: dict[str, Any],
        url: str,
        *,
        referer: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        await self.limiter.wait_url(url)
        purpose, wait_selector = self._purpose_and_wait_selector(url)
        challenge_wait_ms = 20_000
        try:
            challenge_wait_ms = max(3_000, int((ctx or {}).get("x1080x_challenge_wait_ms") or 20_000))
        except Exception:
            challenge_wait_ms = 20_000
        pass_check_attempts = 0
        try:
            pass_check_attempts = max(0, int((ctx or {}).get("x1080x_pass_check_attempts") or 0))
        except Exception:
            pass_check_attempts = 0
        wait_selector_timeout_ms = 8_000
        try:
            wait_selector_timeout_ms = max(1_000, int((ctx or {}).get("x1080x_wait_selector_timeout_ms") or 8_000))
        except Exception:
            wait_selector_timeout_ms = 8_000
        service = get_or_create_page_service(ctx if isinstance(ctx, dict) else self._ctx)
        session_key = self._page_session_key(url)
        request = PageRequest(
            source=self.name,
            url=url,
            purpose=purpose,
            referer=referer,
            session_key=session_key,
            wait_selector=wait_selector,
            runtime_hints={
                "wait_until": "load",
                "settle_ms": 1300,
                "challenge_wait_ms": challenge_wait_ms,
                "pass_check_attempts": pass_check_attempts,
                "wait_selector_timeout_ms": wait_selector_timeout_ms,
            },
        )
        snapshot = await service.open(request)
        meta = dict(snapshot.metadata or {})
        meta.setdefault("fetcher", "web_access")
        meta.setdefault("chain", "web_access")
        meta.setdefault("final_url", snapshot.final_url or url)
        meta.setdefault("status", snapshot.status)
        meta.setdefault("success", snapshot.ok)
        meta.setdefault("blocker", snapshot.page_state)
        meta.setdefault("signals", list(snapshot.errors or []))
        meta.setdefault("wait_selector", wait_selector)
        meta.setdefault("session_key", session_key)
        self._last_fetch_meta = dict(meta)
        return snapshot.html or "", meta

    async def _fetch_html(self, ctx: dict[str, Any], url: str, *, referer: str | None = None) -> str:
        html, _meta = await self._fetch_html_with_meta(ctx, url, referer=referer)
        return html

    def _normalize_link(self, href: str) -> str:
        href = (href or "").strip()
        if not href:
            return ""
        if href.startswith("//"):
            href = "https:" + href
        if href.startswith("/"):
            href = self.base_url + href
        if href.startswith("forum.php") or href.startswith("thread-"):
            href = f"{self.base_url}/{href.lstrip('/')}"
        return href

    def _extract_threads(self, html: str) -> list[dict[str, str]]:  # noqa: C901  # modularity: ignore
        try:
            _require_bs4()
        except Exception:
            return []

        soup = BeautifulSoup(html, "html.parser")
        base_host = (urlparse(self.base_url).hostname or "").lower()

        links: list[dict[str, str]] = []
        anchors = soup.select("a.s.xst, a.xst")
        if not anchors:
            anchors = soup.find_all("a")

        seen: set[str] = set()
        for a in anchors:
            href = self._normalize_link(a.get("href") or "")
            if not href:
                continue
            host = (urlparse(href).hostname or "").lower()
            if host and base_host and host != base_host:
                continue
            low = href.lower()
            if any(x in low for x in ["javascript:", "#", "login", "register"]):
                continue
            if ("viewthread" not in low) and ("thread-" not in low):
                continue

            tid = ""
            m = re.search(r"tid=(\d+)", href)
            if m:
                tid = m.group(1)
            else:
                m2 = re.search(r"thread-(\d+)-", href)
                if m2:
                    tid = m2.group(1)
            if not tid:
                continue
            if tid in seen:
                continue
            seen.add(tid)

            title = a.get_text(" ", strip=True) or ""
            links.append({"tid": tid, "url": href, "title": title})
            if len(links) >= 60:
                break
        return links

    def _extract_title(self, html: str) -> str:
        try:
            _require_bs4()
            soup = BeautifulSoup(html, "html.parser")
            for sel in ["h1", "h2", "title"]:
                node = soup.select_one(sel)
                if node and node.get_text(strip=True):
                    return node.get_text(" ", strip=True)
        except Exception:
            return ""
        return ""

    def _extract_images(self, html: str) -> list[str]:
        urls: list[str] = []
        if not html:
            return urls
        for m in re.finditer(r"\[img\](.*?)\[/img\]", html, re.IGNORECASE | re.DOTALL):
            u = (m.group(1) or "").strip()
            if u:
                urls.append(u)
        try:
            _require_bs4()
            soup = BeautifulSoup(html, "html.parser")
            for img in soup.find_all("img"):
                src = (img.get("src") or "").strip()
                if src:
                    urls.append(src)
        except Exception as exc:
            biz.warn(
                "⚠️ x1080x 图片提取 fallback 失败：已忽略本次图片补充并继续解析正文。建议：如频繁出现请检查详情页 HTML 结构、图片标签格式或 bs4 解析兼容性。",
                exc_info=exc,
            )
        return urls

    def _extract_publish_date(self, html: str) -> str:
        if not html:
            return ""
        m = re.search(r"(?:发表于|发布于)\s*([0-9]{4}[-/.][0-9]{1,2}[-/.][0-9]{1,2}(?:\s+\d{1,2}:\d{2})?)", html)
        if not m:
            return ""
        return _parse_date(m.group(1))

    async def discover(self, ctx: dict) -> list[Candidate]:
        if not self.base_url:
            return []

        job = ctx.get("job")
        params = getattr(job, "params", {}) if job else {}
        if not isinstance(params, dict):
            params = {}

        section = str(params.get("section") or ctx.get("section") or "").strip()
        page_limit = int(params.get("page_limit") or ctx.get("page_limit") or self.page_limit)
        page_limit = max(1, page_limit)

        typeid = self._section_typeid(section) if section else None
        if section and not typeid:
            return []

        cands: list[Candidate] = []
        seen: set[str] = set()

        for page in range(1, page_limit + 1):
            url = self._forum_url(page=page, typeid=typeid)
            html, fetch_meta = await self._fetch_html_with_meta(ctx, url, referer=f"{self.base_url}/forum.php")
            if not html:
                continue

            threads = self._extract_threads(html)
            if not threads:
                continue

            for t in threads:
                tid = t.get("tid") or ""
                if not tid or tid in seen:
                    continue
                seen.add(tid)
                detail_url = t.get("url") or self._detail_url(tid)

                cands.append(
                    Candidate(
                        external_id=str(tid),
                        detail_url=detail_url,
                        meta={
                            "section": section,
                            "typeid": typeid or "",
                            "fid": self.fid,
                            "page": page,
                            "title": t.get("title") or "",
                            "fetch_url": detail_url,
                            "fetch_meta": dict(fetch_meta),
                        },
                    )
                )
        return cands

    async def fetch_detail(self, ctx: dict, cand: Candidate) -> Item:
        m = cand.meta or {}
        tid = str(cand.external_id or "").strip()

        detail_url = str(cand.detail_url or "").strip()
        if not detail_url and tid:
            detail_url = self._detail_url(tid)

        archiver_url = self._archiver_url(tid) if tid else ""
        archiver_html = ""
        archiver_fetch_meta: dict[str, Any] = {}
        if archiver_url:
            archiver_html, archiver_fetch_meta = await self._fetch_html_with_meta(
                ctx,
                archiver_url,
                referer=f"{self.base_url}/forum.php",
            )

        magnet = ""
        mags = extract_magnets(archiver_html)
        if archiver_url:
            record_detail_fetch_attempt(
                ctx,
                source=self.name,
                external_id=tid,
                detail_url=detail_url,
                step="archive",
                fetch_url=archiver_url,
                html=archiver_html,
                magnets=mags,
                fetch_meta=archiver_fetch_meta,
            )
        if mags:
            magnet = mags[0]

        detail_html = ""
        detail_fetch_meta: dict[str, Any] = {}
        if not magnet and detail_url:
            detail_html, detail_fetch_meta = await self._fetch_html_with_meta(
                ctx,
                detail_url,
                referer=f"{self.base_url}/forum.php",
            )
            mags = extract_magnets(detail_html)
            record_detail_fetch_attempt(
                ctx,
                source=self.name,
                external_id=tid,
                detail_url=detail_url,
                step="detail",
                fetch_url=detail_url,
                html=detail_html,
                magnets=mags,
                fetch_meta=detail_fetch_meta,
            )
            if mags:
                magnet = mags[0]

        title = str(m.get("title") or "").strip()
        if not title:
            title = self._extract_title(archiver_html) or self._extract_title(detail_html)

        publish_date = str(m.get("publish_date") or "").strip()
        if not publish_date:
            publish_date = self._extract_publish_date(archiver_html) or self._extract_publish_date(detail_html)

        cover_url = str(m.get("cover_url") or "").strip()
        gallery: list[str] = []
        if not cover_url:
            urls = self._extract_images(archiver_html) + self._extract_images(detail_html)
            cover_url, gallery = choose_cover_and_gallery(urls)

        fetch_meta = dict(detail_fetch_meta or archiver_fetch_meta or self._last_fetch_meta)
        return Item(
            source=self.name,
            external_id=tid,
            title=title,
            publish_date=publish_date or None,
            detail_url=detail_url,
            magnet=magnet,
            section=str(m.get("section") or ""),
            cover_url=cover_url,
            preview_urls=gallery,
            raw={
                **(m or {}),
                "fetch_url": archiver_url or str(m.get("fetch_url") or detail_url),
                "archiver_url": archiver_url,
                "fetch_meta": fetch_meta,
                "archiver_fetch_meta": dict(archiver_fetch_meta),
                "detail_fetch_meta": dict(detail_fetch_meta),
                "archiver_html_len": len(archiver_html or ""),
                "detail_html_len": len(detail_html or ""),
                "archiver_magnet_count": len(extract_magnets(archiver_html)),
                "detail_magnet_count": len(extract_magnets(detail_html)),
                "magnet_preview": magnet[:120] if magnet else "",
            },
        )
