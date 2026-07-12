from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from core.env_utils import env_float, env_int
from core.exceptions.base import ConfigurationError
from crawler.models.types import Candidate, Item
from crawler.pipeline.detail_trace import record_detail_fetch_attempt
from crawler.utils.anti_bot import extract_magnets
from crawler.utils.host_rate_limiter import HostRateLimiter, HostRatePolicy
from crawler.utils.page_signals import has_t66y_positive_signal
from crawler.utils.web_access_assets import fetch_asset_bytes, page_session_key
from services.crawler.numbering import extract_number
from web_access.models import PageRequest
from web_access.service import get_or_create_page_service

try:
    from bs4 import BeautifulSoup  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    BeautifulSoup = None  # type: ignore


def _require_bs4() -> None:
    if BeautifulSoup is None:
        raise ConfigurationError("Missing optional dependency: bs4 (beautifulsoup4)")


def _float_or_default(value: Any, default: float) -> float:
    try:
        parsed = float(value or default)
    except (TypeError, ValueError):
        return float(default)
    return parsed if math.isfinite(parsed) else float(default)


def _int_or_default(value: Any, default: int) -> int:
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return int(default)


class T66yPlugin:
    """T66Y crawler plugin (direct scraping aligned with SHT anti-bot style).

    v37 adds:
    - List fallback to explicit fid sections (thread0806.php?fid=*)
    - RMDOWN link -> magnet resolution
    - Stable title extraction for detail pages
    """

    name = "t66y"
    prefer_queue = "http"
    _ACCESS_BLOCKER_STATES = {"challenge", "cf_hard_challenge", "circuit_open", "transport_error", "login", "login_wall"}

    def __init__(self, ctx: dict[str, Any]):
        self._ctx = ctx
        ua = str(ctx.get("network_user_agent") or "").strip() or None
        timeout_s = _float_or_default(ctx.get("network_timeout_s"), 25.0)

        self.ua = ua or (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1"
        )
        self.timeout_s = timeout_s
        self._last_fetch_meta: dict[str, Any] = {}

        self.base_url = str(ctx.get("t66y_base_url") or "https://t66y.com").rstrip("/")
        self.list_path = str(ctx.get("t66y_list_path") or "/thread0806.php").strip() or "/thread0806.php"

        pol = HostRatePolicy(
            min_delay_s=_float_or_default(ctx.get("crawler_min_delay_s"), env_float("CRAWLER_MIN_DELAY_S", 1.6)),
            max_delay_s=_float_or_default(ctx.get("crawler_max_delay_s"), env_float("CRAWLER_MAX_DELAY_S", 3.8)),
            burst_every=_int_or_default(ctx.get("crawler_burst_every"), env_int("CRAWLER_BURST_EVERY", 8)),
            burst_rest_range_s=(
                _float_or_default(ctx.get("crawler_burst_rest_min_s"), env_float("CRAWLER_BURST_REST_MIN_S", 5.0)),
                _float_or_default(ctx.get("crawler_burst_rest_max_s"), env_float("CRAWLER_BURST_REST_MAX_S", 10.0)),
            ),
        )
        self.limiter = HostRateLimiter(pol)

        # Default mapping derived from current t66y index: section name -> fid
        self.section_map = {
            "亚洲无码原创": "2",
            "亚洲有码原创": "15",
            "欧美原创": "4",
            "动漫原创": "5",
            "国产原创": "25",
            "中字原创": "26",
            "AI破解原创": "28",
        }

    @staticmethod
    def _first_blocker_token(fetch_meta: dict[str, Any]) -> str:
        success = fetch_meta.get("success") is True
        blocker = str(fetch_meta.get("blocker") or fetch_meta.get("page_state") or "").strip()
        if success and (not blocker or blocker == "success"):
            return ""
        if blocker and blocker != "success":
            return blocker
        for token in fetch_meta.get("failure_reasons_in_chain") or []:
            text = str(token or "").strip()
            if text and text != "success":
                return text
        for token in fetch_meta.get("signals") or []:
            text = str(token or "").strip()
            if text and text != "success":
                return text
        return ""

    def _raise_access_blocker(
        self,
        *,
        stage: str,
        fetch_meta: dict[str, Any],
        html: str,
        readable: bool,
    ) -> None:
        blocker = self._first_blocker_token(fetch_meta)
        if not blocker or blocker == "success":
            return
        explicit_failure = fetch_meta.get("success") is False
        if readable and not explicit_failure and blocker not in self._ACCESS_BLOCKER_STATES:
            return
        raise RuntimeError(
            f"t66y {stage} 访问未达到可解析状态："
            f"blocker={blocker}, html_len={len(html or '')}, status={fetch_meta.get('status')}。"
            "这不是普通缺 magnet，请先处理访问层 blocker。"
        )

    async def _get_html(self, url: str, *, referer: str | None = None) -> str:
        await self.limiter.wait_url(url)
        service = get_or_create_page_service(self._ctx if isinstance(self._ctx, dict) else {})
        session_key = page_session_key(self.name, url)
        purpose = self._purpose_for_url(url)
        snapshot = await service.open(
            PageRequest(
                source=self.name,
                url=url,
                purpose=purpose,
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

    async def _fetch_asset_text(
        self,
        url: str,
        *,
        referer: str | None = None,
        purpose: str = "asset",
        session_key: str | None = None,
    ) -> str:
        await self.limiter.wait_url(url)
        resolved_session_key = (session_key or page_session_key(self.name, url)).strip() or None
        body, meta = await fetch_asset_bytes(
            self._ctx if isinstance(self._ctx, dict) else {},
            source=self.name,
            url=url,
            purpose=purpose,
            referer=referer,
            session_key=resolved_session_key,
        )
        self._last_fetch_meta = dict(meta)
        try:
            return body.decode("utf-8")
        except UnicodeDecodeError:
            return body.decode("latin-1", errors="ignore")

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

    def _purpose_for_url(self, url: str) -> str:
        parsed = urlparse(str(url or ""))
        host = (parsed.hostname or "").strip().lower()
        base_host = (urlparse(self.base_url).hostname or "").strip().lower()
        path = (parsed.path or "").strip().lower()
        if host and base_host and host != base_host and not host.endswith(f".{base_host}"):
            return "page"
        if "read.php" in path or "htm_data" in path:
            return "detail"
        return "list"

    def _extract_title(self, html: str) -> str:
        try:
            _require_bs4()
            soup = BeautifulSoup(html, "html.parser")
            if soup.title and soup.title.text:
                return soup.title.text.strip()
        except Exception:
            return ""
        return ""

    def _detail_block(self, html: str):
        try:
            _require_bs4()
            soup = BeautifulSoup(html, "html.parser")
            return soup.select_one("div#conttpc") or soup.select_one("div.tpc_content") or soup.select_one("div#read_tpc") or soup.select_one("body")
        except Exception:
            return None

    def _extract_content_text(self, html: str, *, fallback_title: str = "") -> str:
        block = self._detail_block(html)
        if block is None:
            text = re.sub(r"(?is)<br\s*/?>", "\n", str(html or ""))
            text = re.sub(r"(?is)<[^>]+>", " ", text)
        else:
            text = block.get_text("\n", strip=True)
        for magnet in extract_magnets(text):
            text = text.replace(magnet, "\n")
        lines: list[str] = []
        seen: set[str] = set()
        normalized_title = str(fallback_title or "").strip()
        for chunk in re.split(r"[\r\n]+", text):
            line = re.sub(r"\s+", " ", str(chunk or "")).strip()
            if not line:
                continue
            if normalized_title and line == normalized_title:
                continue
            if line.startswith("查看完整版本") or line.startswith("Powered by") or line.startswith("Discuz!") or line.startswith("© "):
                continue
            if line in {"页:", "[1]"}:
                continue
            if line in seen:
                continue
            seen.add(line)
            lines.append(line)
        return "\n".join(lines)

    def _extract_images(self, html: str) -> list[str]:
        block = self._detail_block(html)
        if block is None:
            return []
        urls: list[str] = []
        seen: set[str] = set()
        for img in block.select("img"):
            raw = str(img.get("ess-data") or img.get("src") or "").strip()
            if not raw or "adblo_ck.jpg" in raw:
                continue
            url = self._normalize_link(raw)
            if not url or url in seen:
                continue
            seen.add(url)
            urls.append(url)
        return urls

    def _build_summary(self, content: str, *, title: str = "") -> str:
        lines = [line.strip() for line in str(content or "").splitlines() if line.strip()]
        if not lines:
            return ""

        normalized_title = str(title or "").strip()
        meta_prefixes = (
            "【影片名稱】：",
            "【出演女優】：",
            "【影片格式】：",
            "【影片大小】：",
            "【影片時間】：",
            "【是否有碼】：",
            "【種子期限】：",
            "【影片預覽】：",
        )
        story_line = next(
            (line for line in lines if line != normalized_title and not any(line.startswith(prefix) for prefix in meta_prefixes)),
            "",
        )
        if story_line:
            return story_line[:200].rstrip() + ("..." if len(story_line) > 200 else "")

        meta_lines = [line for line in lines if line != normalized_title and any(line.startswith(prefix) for prefix in meta_prefixes)]
        if meta_lines:
            summary = " · ".join(meta_lines[:3])
            return summary[:200].rstrip() + ("..." if len(summary) > 200 else "")

        summary = lines[0]
        return summary[:200].rstrip() + ("..." if len(summary) > 200 else "")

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

            # Prefer the post/create timestamp near author cell.
            # a.f10 usually reflects the last reply time and can keep ancient sticky notices
            # looking "fresh" on the target day.
            post_md = ""
            post_ts = row.select_one("td:nth-of-type(3) span[data-timestamp]")
            if post_ts:
                raw_ts = str(post_ts.get("data-timestamp") or "").strip().rstrip("sS")
                if raw_ts.isdigit():
                    try:
                        post_md = datetime.fromtimestamp(int(raw_ts), tz=ZoneInfo("Asia/Shanghai")).strftime("%m-%d")
                    except Exception:
                        post_md = ""
                if not post_md:
                    title_text = str(post_ts.get("title") or "").strip()
                    m_title = re.search(r"(\d{2})-(\d{2})", title_text)
                    if m_title:
                        post_md = f"{m_title.group(1)}-{m_title.group(2)}"

            if not post_md:
                # Compatibility fallback when post timestamp is unavailable.
                row_date_text = ""
                dt = row.select_one("a.f10[data-timestamp]") or row.select_one("a.f10")
                if dt:
                    row_date_text = dt.get_text(" ", strip=True)
                m_md = re.search(r"(\d{2}-\d{2})", row_date_text or "")
                post_md = m_md.group(1) if m_md else ""

            if not post_md:
                continue
            if post_md != target_md:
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
        page_meta = dict(self._last_fetch_meta)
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
                fetch_meta=page_meta,
            )
        self._raise_access_blocker(
            stage="rmdown_page",
            fetch_meta=page_meta,
            html=page_html,
            readable=bool(page_html.strip()),
        )
        ref, reff = self._parse_rmdown_inputs(page_html)
        if not ref or not reff:
            return ""
        url = f"https://rmdown.com/download.php?action=magnet&ref={ref}&reff={reff}"
        magnet_session_key = str(page_meta.get("session_key") or "").strip() or None
        magnet_html = await self._fetch_asset_text(
            url,
            referer=rmdown_link,
            purpose="rmdown_magnet",
            session_key=magnet_session_key,
        )
        mags = extract_magnets(magnet_html)
        magnet_meta = dict(self._last_fetch_meta)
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
                fetch_meta=magnet_meta,
            )
        self._raise_access_blocker(
            stage="rmdown_magnet",
            fetch_meta=magnet_meta,
            html=magnet_html,
            readable=bool(mags) or bool(magnet_html.strip()),
        )
        return mags[0] if mags else ""

    async def _discover_from_list(self, list_url: str, day: str, *, section: str = "") -> list[Candidate]:
        html = await self._get_html(list_url, referer=self.base_url + "/index.php")
        meta = dict(self._last_fetch_meta)
        entries: list[dict[str, str]] = []
        self._raise_access_blocker(
            stage="列表页",
            fetch_meta=meta,
            html=html,
            readable=has_t66y_positive_signal(html, purpose="list"),
        )
        if not html:
            return entries

        entries = self._extract_list_entries_for_day(html, day)
        if not entries:
            # Keep compatibility when date parsing is unavailable.
            entries = self._extract_list_entries(html) if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(day or "").strip()) else []
        if not entries:
            self._raise_access_blocker(
                stage="列表页",
                fetch_meta=meta,
                html=html,
                readable=has_t66y_positive_signal(html, purpose="list"),
            )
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
                        "section": section,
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

    async def _discover_direct(self, day: str, *, section: str = "") -> list[Candidate]:
        try:
            _require_bs4()
        except Exception:
            return []

        target_fid = str(self.section_map.get(section) or "").strip() if section else ""
        list_url = f"{self.base_url}{self.list_path}" + (f"?fid={target_fid}" if target_fid else "")
        blocker_errors: list[str] = []
        saw_non_blocked_fid_attempt = False
        cands = []
        try:
            cands = await self._discover_from_list(list_url, day, section=section)
        except RuntimeError as exc:
            blocker_errors.append(str(exc))
        else:
            if target_fid:
                saw_non_blocked_fid_attempt = True
        if cands:
            return cands

        # Fallback: scan explicit fids derived from section mapping
        fid_pairs = [(section, target_fid)] if target_fid else list(self.section_map.items())
        for sec_name, fid in fid_pairs:
            url = f"{self.base_url}{self.list_path}?fid={fid}"
            try:
                cands = await self._discover_from_list(url, day, section=sec_name)
            except RuntimeError as exc:
                blocker_errors.append(str(exc))
                continue
            saw_non_blocked_fid_attempt = True
            if cands:
                return cands
        if blocker_errors and not saw_non_blocked_fid_attempt:
            raise RuntimeError(blocker_errors[-1])
        return []

    async def discover(self, ctx: dict) -> list[Candidate]:
        job = ctx.get("job")
        params = getattr(job, "params", {}) if job else {}
        day = str(params.get("date") or "").strip()
        section = str(params.get("section") or "").strip()
        if not day:
            return []
        return await self._discover_direct(day, section=section)

    async def fetch_detail(self, ctx: dict, cand: Candidate) -> Item:
        m = cand.meta or {}
        detail_url = str(cand.detail_url or "")
        html = ""
        if detail_url:
            html = await self._get_html(detail_url, referer=self.base_url + "/index.php")
        detail_meta = dict(self._last_fetch_meta)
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
            fetch_meta=detail_meta,
        )
        self._raise_access_blocker(
            stage="详情页",
            fetch_meta=detail_meta,
            html=html,
            readable=bool(detail_mags) or has_t66y_positive_signal(html, purpose="detail"),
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
        if not magnet:
            raise RuntimeError(f"t66y 详情页未解析到 magnet：html_len={len(html or '')}, status={detail_meta.get('status')}。")

        title = str(m.get("title") or "").strip()
        if not title:
            title = self._extract_title(html)

        content = self._extract_content_text(html, fallback_title=title)
        summary = self._build_summary(content, title=title)
        images = self._extract_images(html)
        cover_url = str(m.get("cover_url") or "").strip() or (images[0] if images else "")
        preview_urls = images[1:] if images and cover_url == images[0] else [url for url in images if url != cover_url]

        return Item(
            source=self.name,
            external_id=external_id,
            title=title,
            number=extract_number(title),
            publish_date=str(m.get("publish_date") or "") or None,
            detail_url=detail_url,
            magnet=magnet,
            section=str(m.get("section") or ""),
            cover_url=cover_url,
            preview_urls=preview_urls,
            summary=summary,
            content=content,
            raw={
                **(m or {}),
                "fetch_url": str(m.get("fetch_url") or detail_url),
                "fetch_meta": dict(self._last_fetch_meta),
            },
        )
