from __future__ import annotations

import math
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
from services.crawler.numbering import extract_number
from web_access.models import PageRequest
from web_access.service import get_or_create_page_service

try:
    from bs4 import BeautifulSoup  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    BeautifulSoup = None  # type: ignore


biz = get_biz_logger(__name__)

_ACCESS_BLOCKER_STATES = {"challenge", "cf_hard_challenge", "circuit_open", "transport_error", "login", "login_wall"}


def _require_bs4() -> None:
    if BeautifulSoup is None:
        raise ConfigurationError("Missing optional dependency: bs4 (beautifulsoup4)")


def _parse_date(s: str) -> str:
    return parse_date_only(s, now=datetime.now())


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

        self.page_limit = _int_or_default(ctx.get("x1080x_page_limit") or env_str("CRAWLER_X1080X_PAGE_LIMIT", "9"), 9)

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
                    "MGSHD": 5216,
                    "国产品牌": 5212,
                    "探花精选": 5213,
                    "主播精选": 5217,
                }
            self.section_map = mp

        pol = HostRatePolicy(
            min_delay_s=_float_or_default(ctx.get("crawler_min_delay_s"), 1.6),
            max_delay_s=_float_or_default(ctx.get("crawler_max_delay_s"), 3.8),
            burst_every=_int_or_default(ctx.get("crawler_burst_every"), 8),
            burst_rest_range_s=(
                _float_or_default(ctx.get("crawler_burst_rest_min_s"), 5.0),
                _float_or_default(ctx.get("crawler_burst_rest_max_s"), 10.0),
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
        url = f"{self.base_url}/forum.php?mod=forumdisplay&fid={self.fid}&archiver=1&page={page}"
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

        def is_sticky_or_notice_anchor(anchor: Any) -> bool:
            for parent in [anchor, *list(anchor.parents)]:
                parent_id = str(getattr(parent, "get", lambda _name, _default=None: "")("id", "") or "").lower()
                if parent_id.startswith(("stickthread_", "separatorline", "announcement_")):
                    return True
            return False

        def is_notice_only_fallback_anchor(anchor: Any) -> bool:
            if normal_rows:
                return False
            title_text = anchor.get_text(" ", strip=True)
            if re.match(r"^\s*\[[^\]]*(公告|防屏蔽|地址|通知)[^\]]*\]", title_text):
                return True
            compact_title = re.sub(r"[\s\[\]【】()（）:：!！\-_/|]+", "", title_text)
            if compact_title in {"防屏蔽", "防屏蔽地址", "地址发布", "地址发布页", "最新地址", "永久地址", "公告", "通知"}:
                return True
            if len(compact_title) <= 16 and any(token in compact_title for token in ("防屏蔽", "地址发布", "最新地址", "永久地址")):
                return True
            for parent in [anchor, *list(anchor.parents)]:
                parent_class = " ".join(str(x).lower() for x in (getattr(parent, "get", lambda _name, _default=None: [])("class", []) or []))
                if any(token in parent_class for token in ("notice", "announcement", "sticky")):
                    return True
            return False

        normal_rows = soup.select("tbody[id^='normalthread_'], li[id^='normalthread_']")
        anchors = [a for row in normal_rows for a in row.select("a.s.xst, a.xst")]
        if normal_rows and not anchors:
            anchors = [
                a
                for row in normal_rows
                for a in row.find_all("a")
                if "viewthread" in self._normalize_link(a.get("href") or "").lower() or "thread-" in self._normalize_link(a.get("href") or "").lower()
            ]
        if not normal_rows and not anchors:
            anchors = soup.select("a.s.xst, a.xst")
        if not normal_rows and not anchors:
            anchors = soup.find_all("a")
        anchors = [a for a in anchors if not is_sticky_or_notice_anchor(a) and not is_notice_only_fallback_anchor(a)]

        links: list[dict[str, str]] = []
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
            for sel in ["span#thread_subject", "h1", "h2", "title"]:
                node = soup.select_one(sel)
                if node and node.get_text(strip=True):
                    title = self._normalize_title(node.get_text(" ", strip=True))
                    if title:
                        return title
        except Exception:
            return ""
        return ""

    def _normalize_title(self, title: Any) -> str:
        text = re.sub(r"\s+", " ", str(title or "")).strip()
        if not text:
            return ""
        text = re.sub(r"\s*-\s*BT综合区论坛\s*-\s*Powered by Discuz!\s*Archiver\s*$", "", text, flags=re.IGNORECASE).strip()
        lowered = text.lower()
        if "archiver" in lowered and any(token in lowered for token in ("x1080x", "agaghhh")):
            return ""
        return text

    def _title_from_fetch_meta(self, fetch_meta: dict[str, Any]) -> str:
        meta = dict(fetch_meta or {})
        for key in (
            "challenge_title_after",
            "page_title_after",
            "title_after",
            "title",
            "page_title",
            "challenge_title_before",
            "page_title_before",
            "title_before",
        ):
            title = self._normalize_title(meta.get(key))
            if title:
                return title
        return ""

    def _pick_title(self, *candidates: Any) -> str:
        for candidate in candidates:
            title = self._normalize_title(candidate)
            if title:
                return title
        return ""

    def _clean_content_text(self, text: str, *, title: str = "") -> str:
        raw = str(text or "")
        if not raw.strip():
            return ""
        raw = raw.replace("\xa0", " ")
        raw = re.sub(r"(?is)\[img\].*?\[/img\]", "\n", raw)
        for magnet in extract_magnets(raw):
            raw = raw.replace(magnet, "\n")
        raw = re.sub(r"(?:发表于|发布于)\s*[0-9]{4}[-/.][0-9]{1,2}[-/.][0-9]{1,2}(?:\s+\d{1,2}:\d{2})?", " ", raw)
        lines: list[str] = []
        seen: set[str] = set()
        normalized_title = self._normalize_title(title)
        skip_exact = {"论坛", "›", "发片员", "BT综合区"}
        for chunk in re.split(r"[\r\n]+", raw):
            line = re.sub(r"\s+", " ", chunk).strip()
            if not line:
                continue
            if line in skip_exact:
                continue
            if line.startswith("论坛 ›") or line.startswith("BT综合区 ›"):
                continue
            if line.startswith("› "):
                line = line[2:].strip()
            if normalized_title and line == normalized_title:
                continue
            if not self._normalize_title(line) and "archiver" in line.lower():
                continue
            if line in seen:
                continue
            seen.add(line)
            lines.append(line)
        return "\n".join(lines)

    def _extract_content_text(self, html: str, *, fallback_title: str = "") -> str:
        if not html:
            return ""
        try:
            _require_bs4()
            soup = BeautifulSoup(html, "html.parser")
            body = (
                soup.select_one("td[id^='postmessage_']")
                or soup.select_one("div[id^='postmessage_']")
                or soup.select_one("td.t_f")
                or soup.select_one("div.t_f")
                or soup.select_one("body")
            )
            text = body.get_text("\n", strip=True) if body else soup.get_text("\n", strip=True)
        except Exception:
            text = re.sub(r"(?is)<br\s*/?>", "\n", html)
            text = re.sub(r"(?is)<[^>]+>", " ", text)
        return self._clean_content_text(text, title=fallback_title)

    def _build_summary(self, content: str) -> str:
        lines = [line.strip() for line in str(content or "").splitlines() if line.strip()]
        if not lines:
            return ""

        def is_metadata_line(line: str) -> bool:
            prefixes = (
                "配信開始日：",
                "商品発売日：",
                "収録時間：",
                "出演者：",
                "監督：",
                "メーカー：",
                "レーベル：",
                "ジャンル：",
                "品番：",
                "[b][color=red]下載地址",
                "查看完整版本",
                "Powered by",
                "Discuz!",
                "© ",
                "页:",
                "[1]",
            )
            return any(line.startswith(prefix) for prefix in prefixes)

        story_line = next((line for line in lines if not is_metadata_line(line)), "")
        summary = story_line or lines[0]
        if len(summary) < 30 and len(lines) > 1:
            next_line = next((line for line in lines[1:] if line != summary), "")
            if next_line:
                summary = f"{summary} {next_line}".strip()
        if len(summary) > 200:
            summary = summary[:197].rstrip() + "..."
        return summary

    async def _fetch_archiver_detail(
        self,
        ctx: dict,
        *,
        tid: str,
        detail_url: str,
        step: str = "archive",
        referer: str | None = None,
    ) -> tuple[str, str, dict[str, Any], str, str, str]:
        archiver_url = self._archiver_url(tid) if tid else ""
        if not archiver_url:
            return "", "", {}, "", "", ""

        archiver_html, archiver_fetch_meta = await self._fetch_html_with_meta(
            ctx,
            archiver_url,
            referer=referer or f"{self.base_url}/forum.php",
        )
        archiver_title = self._pick_title(
            self._title_from_fetch_meta(archiver_fetch_meta),
            self._extract_title(archiver_html),
        )
        archiver_content = self._extract_content_text(archiver_html, fallback_title=archiver_title)
        mags = extract_magnets(archiver_html)
        record_detail_fetch_attempt(
            ctx,
            source=self.name,
            external_id=tid,
            detail_url=detail_url,
            step=step,
            fetch_url=archiver_url,
            html=archiver_html,
            magnets=mags,
            fetch_meta=archiver_fetch_meta,
        )
        magnet = mags[0] if mags else ""
        return archiver_url, archiver_html, archiver_fetch_meta, archiver_title, archiver_content, magnet

    @staticmethod
    def _is_readable_success(html: str, fetch_meta: dict[str, Any]) -> bool:
        blocker = str(fetch_meta.get("blocker") or fetch_meta.get("page_state") or "").strip()
        return bool(fetch_meta.get("success")) and blocker not in _ACCESS_BLOCKER_STATES and bool(str(html or "").strip())

    async def _fetch_primary_detail(
        self,
        ctx: dict,
        *,
        tid: str,
        detail_url: str,
        candidate_title: str,
        archiver_title: str,
        archiver_content: str,
        magnet: str,
    ) -> tuple[str, dict[str, Any], str, str, str]:
        need_detail_fetch = bool(detail_url) and (not magnet or not self._pick_title(candidate_title, archiver_title) or not archiver_content)
        if not need_detail_fetch or not detail_url:
            return "", {}, "", "", magnet

        detail_html, detail_fetch_meta = await self._fetch_html_with_meta(
            ctx,
            detail_url,
            referer=f"{self.base_url}/forum.php",
        )
        detail_title = self._pick_title(
            self._extract_title(detail_html),
            self._title_from_fetch_meta(detail_fetch_meta),
        )
        detail_content = self._extract_content_text(
            detail_html,
            fallback_title=detail_title or candidate_title or archiver_title,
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
        return detail_html, detail_fetch_meta, detail_title, detail_content, magnet

    def _raise_missing_magnet(
        self,
        *,
        archiver_html: str,
        archiver_fetch_meta: dict[str, Any],
        detail_html: str,
        detail_fetch_meta: dict[str, Any],
    ) -> None:
        attempt_summaries: list[str] = []
        access_blockers: list[str] = []
        readable_attempt_seen = False
        for step, html_body, meta in (
            ("archive", archiver_html, archiver_fetch_meta),
            ("detail", detail_html, detail_fetch_meta),
        ):
            if not html_body and not meta:
                continue
            blocker = str(meta.get("blocker") or meta.get("page_state") or "").strip()
            success = bool(meta.get("success"))
            html_len = len(html_body or "")
            magnet_count = len(extract_magnets(html_body))
            attempt_summaries.append(f"{step}:blocker={blocker or 'unknown'},html_len={html_len},magnet_count={magnet_count}")
            if success and blocker not in _ACCESS_BLOCKER_STATES and html_len > 0:
                readable_attempt_seen = True
            if (not success) or blocker in _ACCESS_BLOCKER_STATES:
                access_blockers.append(blocker or "unknown")
        if access_blockers and not readable_attempt_seen:
            raise RuntimeError("x1080x 详情页访问未达到可解析状态：" + ", ".join(attempt_summaries) + "。这不是普通缺 magnet，请先处理访问层 blocker。")
        raise RuntimeError("x1080x 详情页未解析到 magnet：" + (", ".join(attempt_summaries) or "no fetch attempts") + "。")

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

    def _looks_like_notice_only_list_page(self, html: str) -> bool:
        raw = str(html or "")
        if not raw.strip():
            return False
        lowered = raw.lower()
        if "normalthread_" in lowered:
            return False
        if any(token in lowered for token in ("stickthread_", "announcement_", "separatorline")):
            return True
        if not any(token in lowered for token in ("threadlisttableid", "id='threadlist'", 'id="threadlist"')):
            return False
        notice_title_markers = ("公告", "防屏蔽", "地址", "通知", "最新地址", "永久地址")
        thread_links = re.findall(r"(?is)<a\b[^>]+href=['\"][^'\"]*(?:viewthread|thread-)[^'\"]*['\"][^>]*>(.*?)</a>", raw)
        if not thread_links:
            return False
        for title in thread_links:
            compact_title = re.sub(r"[\s\[\]【】()（）:：!！\-_/|]+", "", re.sub(r"(?is)<[^>]+>", " ", title))
            if not compact_title:
                continue
            if not any(marker in compact_title for marker in notice_title_markers):
                return False
        return True

    def _discover_access_blocker(self, fetch_meta: dict[str, Any], *, html: str, threads: list[dict[str, str]]) -> str:
        meta = dict(fetch_meta or {})
        blocker = str(meta.get("blocker") or meta.get("page_state") or "").strip()
        success = bool(meta.get("success"))
        failure_reasons = [str(x).strip() for x in (meta.get("failure_reasons_in_chain") or []) if str(x).strip()]
        signals = [str(x).strip() for x in (meta.get("signals") or []) if str(x).strip()]

        if blocker in _ACCESS_BLOCKER_STATES:
            return blocker

        if threads:
            return ""

        if not success:
            if blocker and blocker != "success":
                return blocker
            for token in [*failure_reasons, *signals]:
                if token and token != "success":
                    return token

        if not html:
            for token in [blocker, *failure_reasons, *signals]:
                if token and token != "success":
                    return token

        if success and html and self._looks_like_notice_only_list_page(html):
            return "selector_miss"

        return ""

    def _raise_discover_access_blocker(self, *, page: int, url: str, fetch_meta: dict[str, Any], html: str, threads: list[dict[str, str]]) -> None:
        blocker = self._discover_access_blocker(fetch_meta, html=html, threads=threads)
        if not blocker:
            return

        meta = dict(fetch_meta or {})
        status = meta.get("status")
        success = bool(meta.get("success"))
        chain = str(meta.get("chain") or "").strip()
        failure_reasons = [str(x).strip() for x in (meta.get("failure_reasons_in_chain") or []) if str(x).strip()]
        signals = [str(x).strip() for x in (meta.get("signals") or []) if str(x).strip()]
        details = [
            f"blocker={blocker}",
            f"page={page}",
            f"success={success}",
            f"html_len={len(html or '')}",
            f"threads={len(threads)}",
        ]
        if status is not None:
            details.append(f"status={status}")
        if chain:
            details.append(f"chain={chain}")
        if failure_reasons:
            details.append(f"failure_reasons={','.join(failure_reasons)}")
        if signals:
            details.append(f"signals={','.join(signals)}")
        details.append(f"url={url}")
        raise RuntimeError("x1080x 列表页访问未达到可解析状态：" + ", ".join(details) + "。不要将其静默视为 0 candidates，请先处理访问层 blocker。")

    async def discover(self, ctx: dict) -> list[Candidate]:
        if not self.base_url:
            return []

        job = ctx.get("job")
        params = getattr(job, "params", {}) if job else {}
        if not isinstance(params, dict):
            params = {}

        section = str(params.get("section") or ctx.get("section") or "").strip()
        page_limit = _int_or_default(params.get("page_limit") or ctx.get("page_limit") or self.page_limit, self.page_limit)
        page_limit = max(1, page_limit)

        typeid = self._section_typeid(section) if section else None
        if section and not typeid:
            return []

        cands: list[Candidate] = []
        seen: set[str] = set()

        for page in range(1, page_limit + 1):
            url = self._forum_url(page=page, typeid=typeid)
            html, fetch_meta = await self._fetch_html_with_meta(ctx, url, referer=f"{self.base_url}/forum.php")
            threads = self._extract_threads(html) if html else []
            self._raise_discover_access_blocker(page=page, url=url, fetch_meta=fetch_meta, html=html, threads=threads)
            if not html:
                continue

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

        candidate_title = self._normalize_title(m.get("title") or "")
        archiver_url, archiver_html, archiver_fetch_meta, archiver_title, archiver_content, magnet = await self._fetch_archiver_detail(
            ctx,
            tid=tid,
            detail_url=detail_url,
        )
        detail_html, detail_fetch_meta, detail_title, detail_content, magnet = await self._fetch_primary_detail(
            ctx,
            tid=tid,
            detail_url=detail_url,
            candidate_title=candidate_title,
            archiver_title=archiver_title,
            archiver_content=archiver_content,
            magnet=magnet,
        )
        if not magnet and self._is_readable_success(detail_html, detail_fetch_meta) and not self._is_readable_success(archiver_html, archiver_fetch_meta):
            (
                archiver_url,
                archiver_html,
                archiver_fetch_meta,
                retry_archiver_title,
                retry_archiver_content,
                magnet,
            ) = await self._fetch_archiver_detail(
                ctx,
                tid=tid,
                detail_url=detail_url,
                step="archive_retry_after_detail",
                referer=detail_url or f"{self.base_url}/forum.php",
            )
            archiver_title = retry_archiver_title or archiver_title
            archiver_content = retry_archiver_content or archiver_content

        if not magnet:
            self._raise_missing_magnet(
                archiver_html=archiver_html,
                archiver_fetch_meta=archiver_fetch_meta,
                detail_html=detail_html,
                detail_fetch_meta=detail_fetch_meta,
            )

        title = self._pick_title(detail_title, candidate_title, archiver_title)
        if not title:
            title = self._pick_title(
                self._extract_title(detail_html),
                self._title_from_fetch_meta(detail_fetch_meta),
                self._title_from_fetch_meta(archiver_fetch_meta),
                self._extract_title(archiver_html),
            )

        publish_date = str(m.get("publish_date") or "").strip()
        if not publish_date:
            publish_date = self._extract_publish_date(archiver_html) or self._extract_publish_date(detail_html)

        content = str(m.get("content") or "").strip()
        if not content:
            content = detail_content or archiver_content

        summary = str(m.get("summary") or "").strip()
        if not summary:
            summary = self._build_summary(content)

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
            number=extract_number(title),
            publish_date=publish_date or None,
            detail_url=detail_url,
            magnet=magnet,
            section=str(m.get("section") or ""),
            summary=summary,
            content=content,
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
