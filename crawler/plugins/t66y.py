from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from core.env_utils import env_float, env_int
from core.exceptions.base import ConfigurationError
from crawler.models.types import Candidate, Item
from crawler.pipeline.detail_trace import record_detail_fetch_attempt
from crawler.utils.anti_bot import extract_magnets
from crawler.utils.host_rate_limiter import HostRateLimiter, HostRatePolicy
from web_access.models import PageRequest
from web_access.service import get_or_create_page_service

try:
    from bs4 import BeautifulSoup  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    BeautifulSoup = None  # type: ignore


def _require_bs4() -> None:
    if BeautifulSoup is None:
        raise ConfigurationError("Missing optional dependency: bs4 (beautifulsoup4)")


class T66yPlugin:
    """T66Y crawler plugin (direct scraping aligned with SHT anti-bot style).

    v37 adds:
    - List fallback to explicit fid sections (thread0806.php?fid=*)
    - RMDOWN link -> magnet resolution
    - Stable title extraction for detail pages
    """

    name = "t66y"
    prefer_queue = "http"

    def __init__(self, ctx: dict[str, Any]):
        self._ctx = ctx
        ua = str(ctx.get("network_user_agent") or "").strip() or None
        timeout_s = float(ctx.get("network_timeout_s") or 25)

        self.ua = ua or (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1"
        )
        self.timeout_s = timeout_s
        self._last_fetch_meta: dict[str, Any] = {}

        self.base_url = str(ctx.get("t66y_base_url") or "https://t66y.com").rstrip("/")
        self.list_path = str(ctx.get("t66y_list_path") or "/thread0806.php").strip() or "/thread0806.php"

        pol = HostRatePolicy(
            min_delay_s=float(ctx.get("crawler_min_delay_s") or env_float("CRAWLER_MIN_DELAY_S", 1.6)),
            max_delay_s=float(ctx.get("crawler_max_delay_s") or env_float("CRAWLER_MAX_DELAY_S", 3.8)),
            burst_every=int(ctx.get("crawler_burst_every") or env_int("CRAWLER_BURST_EVERY", 8)),
            burst_rest_range_s=(
                float(ctx.get("crawler_burst_rest_min_s") or env_float("CRAWLER_BURST_REST_MIN_S", 5.0)),
                float(ctx.get("crawler_burst_rest_max_s") or env_float("CRAWLER_BURST_REST_MAX_S", 10.0)),
            ),
        )
        self.limiter = HostRateLimiter(pol)

        # Default mapping derived from current t66y index: section name -> fid
        self.section_map = {
            "亚洲无码原创": "2",
            "亚洲有码原创": "15",
            "欧美无码": "4",
            "动漫": "5",
            "国产精品": "25",
            "高清中文字幕": "26",
        }

    async def _get_html(self, url: str, *, referer: str | None = None) -> str:
        await self.limiter.wait_url(url)
        service = get_or_create_page_service(self._ctx if isinstance(self._ctx, dict) else {})
        session_key = f"{self.name}:{(urlparse(url).hostname or '').strip().lower() or 'site'}"
        snapshot = await service.open(
            PageRequest(
                source=self.name,
                url=url,
                purpose="detail" if ("read.php" in url or "htm_data" in url) else "list",
                referer=referer,
                session_key=session_key,
                wait_selector="body",
                runtime_hints={"wait_until": "domcontentloaded", "settle_ms": 1000},
            )
        )
        self._last_fetch_meta = {
            **dict(snapshot.metadata or {}),
            "fetcher": "web_access",
            "chain": "web_access",
            "session_key": session_key,
            "status": snapshot.status,
            "success": snapshot.ok,
            "blocker": snapshot.page_state,
            "signals": list(snapshot.errors or []),
            "final_url": snapshot.final_url or url,
        }
        return snapshot.html or ""

    def _normalize_link(self, href: str) -> str:
        href = (href or "").strip()
        if not href:
            return ""
        if href.startswith("//"):
            href = "https:" + href
        if href.startswith("/"):
            href = self.base_url + href
        return href

    def _extract_tid(self, url: str) -> str:
        match = re.search(r"/(\d+)\.html(?:$|[?#])", str(url or "")) or re.search(r"[?&]tid=(\d+)", str(url or ""))
        return match.group(1) if match else ""

    def _extract_title(self, html: str) -> str:
        try:
            _require_bs4()
            soup = BeautifulSoup(html, "html.parser")
            if soup.title and soup.title.text:
                return soup.title.text.strip()
        except Exception:
            return ""
        return ""

    def _extract_list_links(self, html: str) -> list[str]:
        return [entry["url"] for entry in self._extract_list_entries(html)]

    def _extract_list_entries(self, html: str) -> list[dict[str, str]]:
        try:
            _require_bs4()
        except Exception:
            return []

        soup = BeautifulSoup(html, "html.parser")
        base_host = (urlparse(self.base_url).hostname or "").lower()

        entries: list[dict[str, str]] = []
        seen: set[str] = set()
        for a in soup.find_all("a"):
            href = self._normalize_link(a.get("href") or "")
            if not href.startswith("http"):
                continue
            host = (urlparse(href).hostname or "").lower()
            if host != base_host:
                continue
            low = href.lower()
            if any(x in low for x in ["javascript:", "#", "login", "register"]):
                continue
            if ("read.php" not in low) and ("htm_data" not in low):
                continue
            if href in seen:
                continue
            seen.add(href)
            entries.append({"url": href, "title": a.get_text(" ", strip=True)})
            if len(entries) >= 24:
                break
        return entries

    def _extract_list_links_for_day(self, html: str, day: str) -> list[str]:
        return [entry["url"] for entry in self._extract_list_entries_for_day(html, day)]

    def _extract_list_entries_for_day(self, html: str, day: str) -> list[dict[str, str]]:  # noqa: C901  # modularity: ignore
        try:
            _require_bs4()
        except Exception:
            return []

        m_day = re.match(r"^\d{4}-(\d{2}-\d{2})$", str(day or "").strip())
        if not m_day:
            return []
        target_md = m_day.group(1)

        soup = BeautifulSoup(html, "html.parser")
        base_host = (urlparse(self.base_url).hostname or "").lower()

        entries: list[dict[str, str]] = []
        seen: set[str] = set()
        for row in soup.select("tr.tr3"):
            a = row.select_one("h3 a")
            if not a:
                continue
            href = self._normalize_link(a.get("href") or "")
            if not href.startswith("http"):
                continue
            host = (urlparse(href).hostname or "").lower()
            if host != base_host:
                continue

            low = href.lower()
            if any(x in low for x in ["javascript:", "#", "login", "register"]):
                continue
            if ("read.php" not in low) and ("htm_data" not in low):
                continue

            # Forum row date usually appears in a.f10 text as "MM-DD HH:MM"
            row_date_text = ""
            dt = row.select_one("a.f10[data-timestamp]") or row.select_one("a.f10")
            if dt:
                row_date_text = dt.get_text(" ", strip=True)
            m_md = re.search(r"(\d{2}-\d{2})", row_date_text or "")
            if not m_md:
                continue
            if m_md.group(1) != target_md:
                continue

            if href in seen:
                continue
            seen.add(href)
            entries.append({"url": href, "title": a.get_text(" ", strip=True)})
            if len(entries) >= 24:
                break
        return entries

    def _parse_rmdown_inputs(self, html: str) -> tuple[str, str]:
        ref = ""
        reff = ""
        if not html:
            return ref, reff
        m_ref = re.search(r'name=["\']ref["\']\s+id=["\']ref["\']\s+value=["\']([^"\']+)["\']', html, re.I) or re.search(
            r'id=["\']ref["\'][^>]*value=["\']([^"\']+)["\']', html, re.I
        )
        if m_ref:
            ref = m_ref.group(1)
        m_reff = re.search(r'name=["\']reff["\']\s+id=["\']reff["\']\s+value=["\']([^"\']+)["\']', html, re.I) or re.search(
            r'id=["\']reff["\'][^>]*value=["\']([^"\']+)["\']', html, re.I
        )
        if m_reff:
            reff = m_reff.group(1)
        return ref, reff

    def _extract_rmdown_link(self, html: str) -> str:
        if not html:
            return ""
        # common patterns: http://rmdown.com/link.php?hash=...
        m = re.search(r"(https?://(?:www\.)?rmdown\.com/link\.php\?hash=[A-Za-z0-9]+)", html, re.I)
        if m:
            return m.group(1)
        # Also accept scheme-less links
        m2 = re.search(r"((?:www\.)?rmdown\.com/link\.php\?hash=[A-Za-z0-9]+)", html, re.I)
        if m2:
            return "https://" + m2.group(1).lstrip("/")
        return ""

    async def _resolve_rmdown_magnet(
        self,
        html: str,
        *,
        referer: str | None = None,
        trace_ctx: dict[str, Any] | None = None,
        external_id: str = "",
        detail_url: str = "",
    ) -> str:
        rmdown_link = self._extract_rmdown_link(html)
        if not rmdown_link:
            return ""
        page_html = await self._get_html(rmdown_link, referer=referer)
        if trace_ctx is not None:
            record_detail_fetch_attempt(
                trace_ctx,
                source=self.name,
                external_id=external_id,
                detail_url=detail_url,
                step="rmdown_page",
                fetch_url=rmdown_link,
                html=page_html,
                magnets=extract_magnets(page_html),
                fetch_meta=dict(self._last_fetch_meta),
            )
        ref, reff = self._parse_rmdown_inputs(page_html)
        if not ref or not reff:
            return ""
        url = f"https://rmdown.com/download.php?action=magnet&ref={ref}&reff={reff}"
        magnet_html = await self._get_html(url, referer=rmdown_link)
        mags = extract_magnets(magnet_html)
        if trace_ctx is not None:
            record_detail_fetch_attempt(
                trace_ctx,
                source=self.name,
                external_id=external_id,
                detail_url=detail_url,
                step="rmdown_magnet",
                fetch_url=url,
                html=magnet_html,
                magnets=mags,
                fetch_meta=dict(self._last_fetch_meta),
            )
        return mags[0] if mags else ""

    async def _discover_from_list(self, list_url: str, day: str) -> list[Candidate]:
        html = await self._get_html(list_url, referer=self.base_url + "/index.php")
        if not html:
            return []

        entries = self._extract_list_entries_for_day(html, day)
        if not entries:
            # Keep compatibility when date parsing is unavailable.
            entries = self._extract_list_entries(html) if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(day or "").strip()) else []
        if not entries:
            return []

        cands: list[Candidate] = []
        for entry in entries:
            u = entry["url"]
            tid = self._extract_tid(u)
            title = entry.get("title") or ""
            cands.append(
                Candidate(
                    external_id=tid or u,
                    detail_url=u,
                    meta={
                        "title": title,
                        "publish_date": day,
                        "cover_url": "",
                        "fetch_url": u,
                        "source_tid": tid,
                        "raw": {"url": u, "external_id_original": u},
                        "fetch_meta": dict(self._last_fetch_meta),
                    },
                )
            )
            if len(cands) >= 12:
                break
        return cands

    async def _discover_direct(self, day: str) -> list[Candidate]:
        try:
            _require_bs4()
        except Exception:
            return []

        list_url = f"{self.base_url}{self.list_path}"
        cands = await self._discover_from_list(list_url, day)
        if cands:
            return cands

        # Fallback: scan explicit fids derived from section mapping
        for fid in self.section_map.values():
            url = f"{self.base_url}{self.list_path}?fid={fid}"
            cands = await self._discover_from_list(url, day)
            if cands:
                return cands
        return []

    async def discover(self, ctx: dict) -> list[Candidate]:
        job = ctx.get("job")
        params = getattr(job, "params", {}) if job else {}
        day = str(params.get("date") or "").strip()
        if not day:
            return []
        return await self._discover_direct(day)

    async def fetch_detail(self, ctx: dict, cand: Candidate) -> Item:
        m = cand.meta or {}
        detail_url = str(cand.detail_url or "")
        html = ""
        if detail_url:
            html = await self._get_html(detail_url, referer=self.base_url + "/index.php")
        external_id = self._extract_tid(detail_url) or str(cand.external_id or "")
        detail_mags = extract_magnets(html)
        record_detail_fetch_attempt(
            ctx,
            source=self.name,
            external_id=external_id,
            detail_url=detail_url,
            step="detail",
            fetch_url=detail_url,
            html=html,
            magnets=detail_mags,
            fetch_meta=dict(self._last_fetch_meta),
        )

        magnet = str(m.get("magnet") or "").strip()
        if not magnet:
            magnet = (
                detail_mags[0]
                if detail_mags
                else await self._resolve_rmdown_magnet(
                    html,
                    referer=detail_url,
                    trace_ctx=ctx,
                    external_id=external_id,
                    detail_url=detail_url,
                )
            )

        title = str(m.get("title") or "").strip()
        if not title:
            title = self._extract_title(html)

        return Item(
            source=self.name,
            external_id=external_id,
            title=title,
            publish_date=str(m.get("publish_date") or "") or None,
            detail_url=detail_url,
            magnet=magnet,
            cover_url=str(m.get("cover_url") or ""),
            raw={
                **(m or {}),
                "fetch_url": str(m.get("fetch_url") or detail_url),
                "fetch_meta": dict(self._last_fetch_meta),
            },
        )
