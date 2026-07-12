from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from core.data_paths import resolve_file_with_data_fallback
from core.env_utils import env_str
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from crawler.models.types import Candidate, Item
from crawler.pipeline.detail_trace import record_detail_fetch_attempt
from crawler.utils.anti_bot import extract_magnets
from crawler.utils.media import choose_cover_and_gallery
from crawler.utils.page_signals import assess_sehuatang_detail_page
from crawler.utils.time_parse import parse_date_only
from services.crawler.numbering import extract_number
from web_access.asset_service import get_or_create_asset_service
from web_access.models import AssetRequest, PageRequest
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


def _int_or_default(value: Any, default: int) -> int:
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return int(default)


def _size_mb_from_text(text: str) -> Optional[int]:
    if not text:
        return None
    m = re.search(r"容量\D*(\d+(?:\.\d+)?)\s*(GB|MB)", text, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).upper()
    return int(val * 1024) if unit == "GB" else int(val)


class SehuatangPlugin:
    """Sehuatang (色花堂) crawler plugin.

    Unified source name: `sehuatang`.

    Internal discover pagination mode (not UI-facing by default):
    - stop_tid (default)
    - by_date
    """

    name = "sehuatang"
    prefer_queue = "http"  # all jobs can run on http queue; browser is spawned on-demand

    def __init__(self, ctx: dict[str, Any]):
        self.base_url = str(
            ctx.get("sehuatang_domain")
            or ctx.get("sehuatang_base_url")
            or env_str("CRAWLER_SEHUATANG_DOMAIN", "")
            or env_str("CRAWLER_SEHUATANG_BASE_URL", "")
            or ""
        ).strip()
        if not self.base_url:
            # reasonable default
            self.base_url = "https://sehuatang.org"
        self.base_url = self.base_url.rstrip("/")
        self._base_host = (urlparse(self.base_url).hostname or "").strip().lower()

        # section map: name -> fid
        self.section_map: dict[str, int] = {}
        raw_map = ctx.get("sehuatang_section_map")
        if isinstance(raw_map, dict) and raw_map:
            for k, v in raw_map.items():
                try:
                    self.section_map[str(k).strip()] = int(v)
                except Exception as e:
                    biz.warn(
                        "⚠️ sehuatang 版块映射项无效：该配置项已跳过，不会静默写入 section_map，请检查版块 fid 是否为整数。",
                        来源=self.name,
                        版块键=str(k),
                        原始值=str(v),
                        影响="该版块名称将无法映射到 fid，相关采集任务可能被直接跳过。",
                        建议="请把 sehuatang_section_map 中的值改成整数 fid。",
                        exc=e,
                    )
                    continue
        if not self.section_map:
            # env: "国产原创:2,中文字幕:103"
            raw = env_str("CRAWLER_SEHUATANG_SECTION_MAP", "").strip()
            mp: dict[str, int] = {}
            for part in [p.strip() for p in raw.split(",") if p.strip()]:
                if ":" in part:
                    k, v = part.split(":", 1)
                    try:
                        mp[k.strip()] = int(v.strip())
                    except Exception as e:
                        biz.warn(
                            "⚠️ CRAWLER_SEHUATANG_SECTION_MAP 配置项无效：该条目已跳过，请按“版块名:整数fid”格式填写。",
                            来源=self.name,
                            版块键=k.strip(),
                            原始值=v.strip(),
                            影响="该版块不会进入 section_map，相关采集任务可能无法定位 fid。",
                            建议="请按“版块名:整数fid”格式配置，例如 高清中文字幕:103。",
                            exc=e,
                        )
                        continue
            if not mp:
                # sane defaults (same as legacy)
                mp = {
                    "国产原创": 2,
                    "亚洲无码原创": 36,
                    "亚洲有码原创": 37,
                    "高清中文字幕": 103,
                    "素人有码系列": 104,
                    "4K原版": 151,
                    "VR视频区": 160,
                    "欧美无码": 38,
                    "动漫原创": 39,
                    "三级写真": 107,
                    "韩国主播": 152,
                }
            self.section_map = mp

        self.page_limit = _int_or_default(ctx.get("sehuatang_page_limit") or env_str("CRAWLER_SEHUATANG_PAGE_LIMIT", "9"), 9)
        self.discover_mode_default = str(ctx.get("sehuatang_discover_mode") or env_str("CRAWLER_SEHUATANG_DISCOVER_MODE", "stop_tid")).strip() or "stop_tid"

        default_cover_dir = resolve_file_with_data_fallback("/data/crawler/covers", fallback_name="crawler/covers", managed_prefix="/data")[0]
        self.cover_dir = Path(env_str("CRAWLER_COVER_DIR", str(default_cover_dir)))
        self.cover_dir.mkdir(parents=True, exist_ok=True)

    def _section_fid(self, section: str) -> Optional[int]:
        section = (section or "").strip()
        if not section:
            return None
        v = self.section_map.get(section)
        return int(v) if v is not None else None

    def _forum_url(self, fid: int, page: int) -> str:
        return f"{self.base_url}/forum.php?mod=forumdisplay&fid={fid}&page={page}"

    def _is_forum_list_url(self, url: str) -> bool:
        raw = str(url or "")
        return "forumdisplay" in raw or "mod=forumdisplay" in raw

    def _is_detail_url(self, url: str) -> bool:
        raw = str(url or "")
        return "viewthread" in raw or "thread-" in raw

    def _browser_wait_selector(self, url: str) -> str:
        if self._is_forum_list_url(url):
            return "tbody[id^='normalthread_']"
        if self._is_detail_url(url):
            return "span#thread_subject"
        return ""

    async def _fetch_html(self, ctx: dict[str, Any], url: str) -> tuple[str, dict[str, Any]]:
        wait_target = self._browser_wait_selector(url)
        purpose = "detail" if self._is_detail_url(url) else "list"
        service = get_or_create_page_service(ctx if isinstance(ctx, dict) else {})
        session_key = f"{self.name}:{self._base_host or 'site'}"
        snapshot = await service.open(
            PageRequest(
                source=self.name,
                url=url,
                purpose=purpose,
                referer=self.base_url,
                session_key=session_key,
                wait_selector=wait_target or None,
                runtime_hints={
                    "wait_until": "domcontentloaded",
                    "settle_ms": 1200,
                },
            )
        )
        meta = dict(snapshot.metadata or {})
        meta.setdefault("fetcher", "web_access")
        meta.setdefault("chain", "web_access")
        meta.setdefault("status", snapshot.status)
        meta.setdefault("success", snapshot.ok)
        meta.setdefault("blocker", snapshot.page_state)
        meta.setdefault("signals", list(snapshot.errors or []))
        meta.setdefault("final_url", snapshot.final_url or url)
        meta.setdefault("session_key", session_key)
        meta["wait_target"] = wait_target
        return snapshot.html or "", meta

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

    def _raise_discover_access_blocker(
        self,
        *,
        url: str,
        page: int,
        fetch_meta: dict[str, Any],
        readable_content: bool,
        html_len: int,
    ) -> None:
        blocker = self._first_blocker_token(fetch_meta)
        if not blocker or blocker == "success":
            return
        explicit_failure = fetch_meta.get("success") is False
        if readable_content and not explicit_failure and blocker not in _ACCESS_BLOCKER_STATES:
            return
        raise RuntimeError(
            "sehuatang 列表页访问未达到可解析状态："
            f"blocker={blocker}, page={page}, html_len={html_len}, "
            f"status={fetch_meta.get('status')}, chain={fetch_meta.get('chain')}, url={url}。"
            "不要将其静默视为 0 candidates，请先处理访问层 blocker。"
        )

    async def discover(self, ctx: dict[str, Any]) -> list[Candidate]:  # noqa: C901  # modularity: ignore
        params = (ctx.get("params") or {}) if isinstance(ctx.get("params"), dict) else {}
        section = str(params.get("section") or ctx.get("section") or "").strip()

        discover_mode = str(params.get("discover_mode") or params.get("scan_mode") or self.discover_mode_default).strip() or self.discover_mode_default
        target_date = str(params.get("date") or ctx.get("date") or "").strip()
        stop_tid = int(params.get("stop_tid") or 0) if str(params.get("stop_tid") or "").isdigit() else 0

        # Step2 PR2: allow per-plan override via job params
        page_limit_raw = params.get("page_limit", None)
        try:
            page_limit = int(page_limit_raw) if page_limit_raw is not None else int(self.page_limit)
        except Exception as e:
            biz.warn(
                "⚠️ sehuatang page_limit 配置无效：已回退到默认页数，请把 page_limit 配成 1-200 的整数。",
                来源=self.name,
                原始值=str(page_limit_raw),
                默认值=int(self.page_limit),
                影响="本次 discover 将按默认 page_limit 扫描，避免静默使用异常值。",
                建议="请把 page_limit 配置成 1-200 之间的整数。",
                exc=e,
            )
            page_limit = int(self.page_limit)
        page_limit = max(1, min(200, page_limit))

        fid = self._section_fid(section)
        if not fid:
            biz.warn("⚠️ sehuatang 版块未映射到 fid：已跳过该版块采集。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 版块=section)
            return []

        _require_bs4()
        cands: list[Candidate] = []
        consecutive_no_new = 0
        saw_any_hit = False

        # --- per-section counters (for human-readable end-of-section summary) ---
        pages_scanned = 0
        parsed_threads_total = 0
        new_candidates_total = 0
        old_tid_filtered_total = 0
        max_tid_seen = 0
        stop_reason = "达到page_limit"

        # --- per-section fetch stats ---
        web_access_pages = 0
        fallback_pages = 0
        challenge_pages = 0

        # --- per-section page kind stats (clearer diagnosis for 解析帖子=0) ---
        pc_list_pages = 0
        mobile_list_pages = 0
        login_wall_pages = 0
        challenge_final_pages = 0
        selector_miss_pages = 0

        for page in range(1, page_limit + 1):
            pages_scanned = page
            url = self._forum_url(fid, page)
            html, fetch_meta = await self._fetch_html(ctx, url)
            soup = BeautifulSoup(html, "html.parser")
            # --- quick page diagnostics (to explain why parsing yields 0) ---
            html_len = len(html or "")
            page_title = ""
            try:
                if soup.title:
                    page_title = soup.title.get_text(" ", strip=True)
            except Exception as e:
                biz.warn(
                    "⚠️ sehuatang 页面标题提取失败：将继续按无标题页面处理。",
                    来源=self.name,
                    页面URL=url,
                    影响="页面诊断日志中的标题字段将为空，但不会影响后续 DOM 解析。",
                    建议="请检查页面 HTML 结构是否异常，或结合 blocker/signals 一起排查。",
                    exc=e,
                )
                page_title = ""

            blocker = str(fetch_meta.get("blocker") or "")
            success = bool(fetch_meta.get("success"))
            signals = [str(x) for x in (fetch_meta.get("signals") or []) if str(x)]

            links_mobile = soup.select("a[href*='mod=viewthread'][href*='tid=']")
            mobile_link_count = len(links_mobile)
            rows = soup.select("tbody[id^='normalthread_']")
            self._raise_discover_access_blocker(
                url=url,
                page=page,
                fetch_meta=fetch_meta,
                readable_content=bool(rows) or mobile_link_count > 0,
                html_len=html_len,
            )
            page_hits = 0  # for by_date mode: number of rows matching target_date
            page_new = 0
            page_old_filtered = 0
            page_parsed_threads = 0

            for row in rows:
                a = row.select_one("a.s.xst")
                if not a:
                    continue

                page_parsed_threads += 1
                href = a.get("href") or ""
                title = (a.get_text() or "").strip()

                date_title = ""
                span = row.select_one("td.by em span[title]")
                if span and span.get("title"):
                    date_title = span.get("title") or ""
                else:
                    em = row.select_one("td.by em")
                    if em:
                        date_title = em.get_text(" ", strip=True)
                d = _parse_date(date_title)

                if discover_mode == "by_date" and target_date:
                    if d != target_date:
                        continue

                tid = ""
                m = re.search(r"tid=(\d+)", href)
                if m:
                    tid = m.group(1)
                else:
                    m2 = re.search(r"thread-(\d+)-", href)
                    if m2:
                        tid = m2.group(1)

                if (tid or "").isdigit():
                    max_tid_seen = max(max_tid_seen, int(tid))

                detail_url = href
                if detail_url and detail_url.startswith("./"):
                    detail_url = self.base_url + detail_url[1:]
                if detail_url.startswith("forum.php") or detail_url.startswith("thread-"):
                    detail_url = f"{self.base_url}/{detail_url.lstrip('/')}" if not detail_url.startswith("http") else detail_url

                if discover_mode == "stop_tid" and stop_tid:
                    if (tid or "").isdigit() and int(tid) <= stop_tid:
                        page_old_filtered += 1
                        continue

                page_hits += 1
                page_new += 1
                saw_any_hit = True

                cands.append(
                    Candidate(
                        external_id=str(tid or ""),
                        detail_url=detail_url,
                        meta={
                            "section": section,
                            "publish_date": (target_date or d or ""),
                            "title": title,
                            "fid": fid,
                            "page": page,
                            "discover_mode": discover_mode,
                            "fetch_meta": dict(fetch_meta),
                        },
                    )
                )

            # --- mobile list fallback (e.g. forumdisplay&mobile=2) ---
            if page_parsed_threads == 0 and mobile_link_count > 0:
                seen_tid: set[str] = set()
                for a in links_mobile:
                    href = a.get("href") or ""
                    if not href:
                        continue
                    m = re.search(r"tid=(\d+)", href)
                    if not m:
                        continue
                    tid = m.group(1)
                    if tid in seen_tid:
                        continue
                    title = (a.get_text() or "").strip()
                    if not title:
                        continue

                    # best-effort date: search nearby text for YYYY-MM-DD
                    date_title = ""
                    li = a.find_parent("li")
                    if li:
                        li_txt = li.get_text(" ", strip=True)
                        mm = re.search(r"(\d{4}-\d{1,2}-\d{1,2})", li_txt)
                        if mm:
                            date_title = mm.group(1)
                    d = _parse_date(date_title) if date_title else ""

                    if discover_mode == "by_date" and target_date:
                        if d != target_date:
                            continue

                    if (tid or "").isdigit():
                        max_tid_seen = max(max_tid_seen, int(tid))

                    detail_url = href
                    if detail_url and detail_url.startswith("./"):
                        detail_url = self.base_url + detail_url[1:]
                    if detail_url.startswith("forum.php") or detail_url.startswith("thread-"):
                        detail_url = f"{self.base_url}/{detail_url.lstrip('/')}" if not detail_url.startswith("http") else detail_url

                    if discover_mode == "stop_tid" and stop_tid:
                        if int(tid) <= stop_tid:
                            page_old_filtered += 1
                            continue

                    page_parsed_threads += 1
                    page_hits += 1
                    page_new += 1
                    saw_any_hit = True
                    seen_tid.add(tid)

                    cands.append(
                        Candidate(
                            external_id=str(tid),
                            detail_url=detail_url,
                            meta={
                                "section": section,
                                "publish_date": (target_date or d or ""),
                                "title": title,
                                "fid": fid,
                                "page": page,
                                "discover_mode": discover_mode,
                                "page_kind": "mobile_list",
                                "fetch_meta": dict(fetch_meta),
                            },
                        )
                    )

            # --- classify this page for logging ---
            if rows:
                page_kind = "pc_list"
                pc_list_pages += 1
            elif mobile_link_count > 0:
                page_kind = "mobile_list"
                mobile_list_pages += 1
            elif blocker == "challenge":
                page_kind = "challenge"
                challenge_final_pages += 1
            elif blocker == "login_wall":
                page_kind = "login_wall"
                login_wall_pages += 1
            else:
                page_kind = blocker or "selector_miss"
                selector_miss_pages += 1
            should_break = False
            if discover_mode == "stop_tid":
                if page_new == 0:
                    consecutive_no_new += 1
                    if consecutive_no_new >= 2:
                        stop_reason = "连续2页无新帖"
                        should_break = True
                else:
                    consecutive_no_new = 0
            elif discover_mode == "by_date" and target_date:
                if page_hits == 0 and saw_any_hit:
                    consecutive_no_new += 1
                    if consecutive_no_new >= 2:
                        stop_reason = "连续2页无目标日期帖子"
                        should_break = True
                elif page_hits > 0:
                    consecutive_no_new = 0

            # per-page detail (gated by BIZ_DETAIL=NSFW)
            biz.detail(
                "色花堂板块扫描页完成",
                板块=section,
                fid=fid,
                页=page,
                解析帖子=page_parsed_threads,
                新候选=page_new,
                旧帖过滤=page_old_filtered,
                连续空页=consecutive_no_new,
                空页类型=("无新帖" if discover_mode == "stop_tid" else ("无目标日期" if (discover_mode == "by_date" and target_date) else "")),
                触发提前停止=bool(should_break),
                获取方式=str(fetch_meta.get("fetcher") or ""),
                fallback链=str(fetch_meta.get("chain") or ""),
                fallback原因=str(fetch_meta.get("fallback_reason") or ""),
                blocker=blocker,
                success=success,
                signals=",".join(signals),
                challenge=bool(fetch_meta.get("challenge_seen")),
                页面类型=str(page_kind),
                页面标题=str(page_title),
                HTML长度=int(html_len),
                wait_target=str(fetch_meta.get("wait_target") or ""),
                最终URL=str(fetch_meta.get("final_url") or ""),
                HTTP状态=fetch_meta.get("status"),
                discover_mode=discover_mode,
                stop_tid=stop_tid,
            )

            # accumulate fetch stats
            fetcher = str(fetch_meta.get("fetcher") or "")
            if fetcher == "web_access":
                web_access_pages += 1
            if bool(fetch_meta.get("fallback")) or ("->" in str(fetch_meta.get("chain") or "")):
                fallback_pages += 1
            if blocker == "challenge" or bool(fetch_meta.get("challenge_seen")):
                challenge_pages += 1

            parsed_threads_total += page_parsed_threads
            new_candidates_total += page_new
            old_tid_filtered_total += page_old_filtered

            if should_break:
                break

        # end-of-section summary (always visible, 1 line per section)
        max_tid_candidate = 0
        for c in cands:
            if (c.external_id or "").isdigit():
                max_tid_candidate = max(max_tid_candidate, int(c.external_id))

        biz.ok(
            "色花堂板块扫描完成",
            板块=section,
            fid=fid,
            discover_mode=discover_mode,
            页数=pages_scanned,
            page_limit=page_limit,
            解析帖子=parsed_threads_total,
            新候选=new_candidates_total,
            旧帖过滤=old_tid_filtered_total,
            停止原因=stop_reason,
            stop_tid=stop_tid,
            max_tid=(max_tid_candidate or 0),
            latest_tid_seen=(max_tid_seen or 0),
            获取方式统计=f"web_access:{web_access_pages}",
            fallback页数=fallback_pages,
            challenge页数=challenge_pages,
            页面类型统计=f"pc:{pc_list_pages} mobile:{mobile_list_pages} login:{login_wall_pages} challenge:{challenge_final_pages} miss:{selector_miss_pages}",
        )

        return cands

    async def fetch_detail(self, ctx: dict[str, Any], cand: Candidate) -> Item:  # noqa: C901  # modularity: ignore
        _require_bs4()
        html, fetch_meta = await self._fetch_html(ctx, cand.detail_url)
        assessment = assess_sehuatang_detail_page(html)
        detail_magnets = extract_magnets(html)
        raw_blocker = str(fetch_meta.get("blocker") or fetch_meta.get("page_state") or "").strip()
        if not raw_blocker:
            raw_blocker = self._first_blocker_token(fetch_meta)
        explicit_failure = fetch_meta.get("success") is False
        should_raise_raw_blocker = (
            raw_blocker
            and raw_blocker != "success"
            and not assessment.success
            and not detail_magnets
            and (explicit_failure or raw_blocker in _ACCESS_BLOCKER_STATES)
        )
        effective_trace_blocker = raw_blocker
        if not should_raise_raw_blocker and not assessment.success:
            effective_trace_blocker = str(assessment.blocker or raw_blocker or "").strip()
        record_detail_fetch_attempt(
            ctx,
            source=self.name,
            external_id=str(cand.external_id or ""),
            detail_url=str(cand.detail_url or ""),
            step="detail",
            fetch_url=str(fetch_meta.get("final_url") or cand.detail_url or ""),
            html=html,
            magnets=detail_magnets,
            fetch_meta={
                **dict(fetch_meta),
                "success": bool(assessment.success and not should_raise_raw_blocker),
                "blocker": effective_trace_blocker,
                "page_state": effective_trace_blocker,
                "raw_success": fetch_meta.get("success"),
                "raw_blocker": fetch_meta.get("blocker") or fetch_meta.get("page_state"),
                "assessment_blocker": assessment.blocker,
                "assessment_success": assessment.success,
                "assessment_signals": list(assessment.signals),
            },
        )
        if should_raise_raw_blocker:
            raise RuntimeError(
                "sehuatang 详情页访问未达到可解析状态："
                f"blocker={raw_blocker}, assessment={assessment.blocker}, "
                f"html_len={len(html or '')}, status={fetch_meta.get('status')}。"
                "这不是普通缺 magnet，请先处理访问层 blocker。"
            )
        if not assessment.success:
            biz.warn(
                "⚠️ 色花堂详情页未达到可解析状态：当前页面缺少标题、正文等关键节点，或仍处于登录墙/挑战页，"
                "本次将终止详情解析。请结合 blocker、signals 与最终 URL 排查登录态、"
                "反爬拦截或页面结构变更。",
                地址=cand.detail_url,
                external_id=cand.external_id,
                blocker=assessment.blocker,
                signals=",".join(assessment.signals),
                获取方式=str(fetch_meta.get("fetcher") or ""),
                fallback链=str(fetch_meta.get("chain") or ""),
                wait_target=str(fetch_meta.get("wait_target") or ""),
                最终URL=str(fetch_meta.get("final_url") or ""),
                影响="本条详情将终止解析，不会误把登录墙或挑战页当成正常正文入库。",
                建议="请检查 Cookie/storage_state 是否仍有效，并确认页面关键节点选择器是否需要更新。",
            )
            reason_map = {
                "challenge": "当前页面仍是挑战页",
                "login_wall": "当前页面被登录墙/隐藏内容拦截",
                "empty": "当前页面为空",
                "selector_miss": "当前页面缺少标题/正文关键节点",
            }
            reason = reason_map.get(assessment.blocker, "当前页面未达到可解析状态")
            raise RuntimeError(f"sehuatang 详情页解析失败：{reason}（blocker={assessment.blocker}, signals={','.join(assessment.signals)}）。")

        soup = BeautifulSoup(html, "html.parser")
        title_el = soup.select_one("span#thread_subject")
        title = title_el.get_text(strip=True) if title_el else (cand.meta.get("title") or "")
        body = soup.select_one("td[id^='postmessage_']") or soup.select_one("td.t_f")
        body_text = body.get_text("\n", strip=True) if body else ""

        magnets = []
        for li in soup.select("div.blockcode li"):
            magnets = extract_magnets(li.get_text(" ", strip=True))
            if magnets:
                break
        if not magnets:
            magnets = extract_magnets(body_text) or detail_magnets
        magnet = magnets[0] if magnets else ""
        if not magnet:
            raise RuntimeError(
                f"sehuatang 详情页未解析到 magnet：assessment={assessment.blocker}, html_len={len(html or '')}, status={fetch_meta.get('status')}。"
            )

        size_mb = _size_mb_from_text(body_text)

        urls: list[str] = []
        for i in soup.select("td[id^='postmessage_'] img[zoomfile], td[id^='postmessage_'] img[src], td.t_f img[zoomfile], td.t_f img[src]"):
            u = i.get("zoomfile") or i.get("src") or ""
            if u:
                urls.append(u)
        cover_url, gallery = choose_cover_and_gallery(urls)

        cover_path = ""
        if cover_url and bool(ctx.get("cover_download_enabled", True)):
            if cover_url.startswith("//"):
                cover_url = "https:" + cover_url
            if cover_url.startswith("/"):
                cover_url = self.base_url.rstrip("/") + cover_url

            date_part = (cand.meta.get("publish_date") or "").strip() or datetime.now().strftime("%Y-%m-%d")
            sec = (cand.meta.get("section", "") or "unknown").strip() or "unknown"
            fname = hashlib.sha1((cover_url + (cand.external_id or "") + date_part).encode("utf-8")).hexdigest() + ".jpg"
            out_dir = self.cover_dir / self.name / sec / date_part
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / fname
            if not out_path.exists():
                try:
                    asset_service = get_or_create_asset_service(ctx if isinstance(ctx, dict) else {})
                    snapshot = await asset_service.fetch(
                        AssetRequest(
                            source=self.name,
                            url=cover_url,
                            purpose="cover",
                            referer=cand.detail_url or self.base_url,
                            session_key=f"{self.name}:{self._base_host or 'site'}",
                            prefer_session=True,
                            metadata={"detail_url": cand.detail_url or self.base_url},
                        )
                    )
                    if snapshot.ok and snapshot.body:
                        await asyncio.to_thread(out_path.write_bytes, snapshot.body)
                    else:
                        raise RuntimeError(",".join(snapshot.errors or ["asset_fetch_failed"]))
                except Exception as e:
                    biz.warn(
                        "⚠️ sehuatang 封面下载失败：已跳过本地化封面，不影响条目入库。请结合封面地址与详情页 URL 排查 Referer、Cookie 或防盗链限制。",
                        封面地址=cover_url,
                        详情页=str(cand.detail_url or ""),
                        影响="条目仍会继续入库，只是 cover_path 可能为空。",
                        建议="请检查图片源站是否要求 Referer、登录态或额外请求头。",
                        exc=e,
                    )
            cover_path = str(out_path) if out_path.exists() else ""

        return Item(
            source=self.name,
            external_id=cand.external_id,
            title=title,
            number=extract_number(title),
            publish_date=cand.meta.get("publish_date") or None,
            detail_url=cand.detail_url,
            magnet=magnet or None,
            size_mb=size_mb,
            section=cand.meta.get("section", ""),
            category=None,
            cover_url=cover_url or None,
            cover_path=cover_path or None,
            raw={
                "candidate": asdict(cand),
                "body": body_text[:2000],
                "gallery": gallery,
                "fetch_meta": dict(fetch_meta),
                "assessment": {"blocker": assessment.blocker, "success": assessment.success, "signals": list(assessment.signals)},
            },
        )
