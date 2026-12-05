"""Read resources displayed by a site's ordinary Telegram bot."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import TYPE_CHECKING, Protocol

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceProvenance, SearchQuery, SourceOutcome
from ports.media_workflows.search import PagedSearchSource, PageProgress, SearchPosition, resume_stream
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.coordinator import SourceHits, source_status
from services.media_workflows.search.normalizer import ResourceNormalizer, classify_resource
from services.media_workflows.search.query_planner import QueryPlanner
from services.media_workflows.search.site_links import is_empty_search_notice, public_search_term
from services.media_workflows.stores.events import wall_time_ms

if TYPE_CHECKING:
    from integrations.media_workflows.telegram_adapter import TelegramBotResult

_HANDLE = re.compile(r"[A-Za-z][A-Za-z0-9_]{4,31}")
_REPLY_LIMIT = 50
_TEXT_LIMIT = 16_384
_UNRECOGNIZED = "SITE_BOT_RESOURCE_LINK_UNAVAILABLE"
_GATES = (
    ("SITE_BOT_LOGIN_REQUIRED", r"(?:请先|请|需要|必须)(?:登录|登入|绑定账号)|(?:尚未|未)(?:登录|绑定账号)|(?:login|log in|sign in) required"),
    ("SITE_BOT_TIER_REQUIRED", r"(?:仅限|仅).{0,16}(?:会员|VIP|等级).{0,12}(?:查看|搜索|使用|访问)|(?:等级|权限)不足|(?:membership|premium) required"),
    ("SITE_BOT_VERIFICATION_REQUIRED", r"(?:请|需要|必须).{0,10}(?:人机|安全|身份)验证|(?:请先|需要)验证(?:账号|账户)|verification required|captcha required"),
    ("SITE_BOT_UNLOCK_REQUIRED", r"(?:请|需要).{0,18}(?:确认解锁|先解锁)|(?:未|尚未)解锁|解锁后(?:查看|获取)|unlock required|confirm(?: the)? unlock"),
    ("SITE_BOT_SEARCH_COMMAND_UNAVAILABLE", r"未知命令|不支持此命令|没有可用搜索命令|unknown command|command not found"),
)
_GATE_PATTERNS = tuple((code, re.compile(pattern, re.IGNORECASE)) for code, pattern in _GATES)
_GATE_CODES = frozenset(code for code, _ in _GATES)
_TITLE_FIELD = re.compile(r"^(?:片名|剧名|标题|资源名称|title)\s*[:：]\s*", re.IGNORECASE)
_MEDIA_FIELD = re.compile(r"^(?:(?:年份|year)\s*[:：]\s*(\d{4})|(?:季集|集数|episode)\s*[:：]\s*(S\d{1,3}E\d{1,4}(?:-E?\d{1,4})?))$", re.IGNORECASE)
_PASSWORD_HINT = re.compile(r"(?:提取码|访问码|密码|pwd|password)\s*[:：=]\s*([A-Za-z0-9]{2,24})(?![A-Za-z0-9])", re.IGNORECASE)
_URL = re.compile(r"(?:https?://|magnet:\?)[^\s<>\"']+", re.IGNORECASE)
_TRAILING_PUNCTUATION = "，。；）】）》,;)]}"
_LINK_LABEL = re.compile(r"(?:资源(?:链接)?|分享(?:链接)?|链接|网盘|磁力|magnet|115|夸克|百度|下载|地址)", re.IGNORECASE)
_NOT_CONFIGURED = frozenset({"SEARCH_AUTH_REQUIRED", "CREDENTIAL_UNAVAILABLE", "TELEGRAM_SESSION_REVOKED", "SITE_BOT_LOGIN_REQUIRED"})
_UNSUPPORTED = frozenset({"TELEGRAM_BOT_SEARCH_UNAVAILABLE", "TELEGRAM_BOT_INTERACTION_REQUIRED", _UNRECOGNIZED, *(code for code, _ in _GATES[1:])})


class _Telegram(Protocol):
    async def generation(self) -> int: ...

    async def search_bot(self, generation: int, bot_username: str, term: str, limit: int) -> tuple[TelegramBotResult, ...]: ...


def _reply_lines(text: str) -> list[str]:
    lines = []
    explicit_title = False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            explicit_title = False
            continue
        if explicit_title and (field := _MEDIA_FIELD.fullmatch(line)):
            lines[-1] += f" ({field[1]})" if field[1] else f" {field[2]}"
            continue
        explicit_title = _TITLE_FIELD.match(line) is not None
        lines.append(_TITLE_FIELD.sub("", line))
    return lines


@dataclass(frozen=True, slots=True)
class _ReplyLine:
    title: str
    urls: tuple[str, ...]
    passwords: frozenset[str]
    gate: str | None


def _reply_records(text: str) -> list[list[_ReplyLine]]:
    records = []
    for paragraph in re.split(r"\n\s*\n", text):
        record = []
        has_link = False
        for line in _reply_lines(paragraph):
            urls = tuple(dict.fromkeys(match.group().rstrip(_TRAILING_PUNCTUATION) for match in _URL.finditer(line)))
            caption = _URL.sub("", line)
            gate = next((code for code, pattern in _GATE_PATTERNS if pattern.search(caption)), None)
            title = _PASSWORD_HINT.sub("", caption).strip(" #\t:：|-")
            if _LINK_LABEL.fullmatch(title):
                title = ""
            if has_link and title and not gate:
                records.append(record)
                record, has_link = [], False
            record.append(_ReplyLine(title, urls, frozenset(_PASSWORD_HINT.findall(caption)), gate))
            has_link |= bool(urls)
        if record:
            records.append(record)
    return records


def _record_resources(record: list[_ReplyLine]) -> list[dict]:
    resources = []
    standalone = set()
    headings = {line.title for line in record if line.title}
    title = headings.pop() if len(headings) == 1 else ""
    for line in record:
        if not line.urls:
            standalone.update(line.passwords)
            continue
        row = [{"url": url, "title": title, "password": None} for url in line.urls]
        _attach_passwords(row, line.passwords)
        resources.extend(row)
    _attach_passwords(resources, standalone)
    return resources


def _displayed_resources(reply: TelegramBotResult) -> tuple[list[dict], str | None]:
    records = _reply_records(reply.text)
    visible = []
    gate = None
    for record in records:
        if reason := next((line.gate for line in record if line.gate), None):
            gate = gate or reason
            if not any(line.urls or (line.title and not line.gate) for line in record):
                return [], reason  # A standalone access prompt has no narrower scope.
        else:
            visible.extend(_record_resources(record))
    # Detached entity/button URLs carry no line or record coordinates.
    if reply.links and not gate:
        shown = {resource["url"] for resource in visible}
        urls = tuple(dict.fromkeys(link for link in reply.links if link not in shown))
        captions = [line.title for record in records for line in record if line.title]
        heading = captions[0] if not visible and len(records) == 1 and len(captions) == 1 else ""
        detached = [{"url": url, "title": heading, "password": None} for url in urls]
        if heading:
            passwords = {password for line in records[0] for password in line.passwords}
            _attach_passwords(detached, passwords)
        visible.extend(detached)
    return visible, gate


def _attach_passwords(resources: list[dict], passwords: set[str] | frozenset[str]) -> None:
    if not passwords:
        return
    supported = []
    for resource in resources:
        try:
            kind, _, _, embedded = classify_resource(resource["url"])
        except MediaWorkflowError:
            continue
        if kind == "share":
            supported.append((resource, embedded))
    for resource, embedded in supported:
        if embedded is not None or resource["password"] is not None or resource.get("ambiguous_access"):
            continue
        if len(supported) == 1 and len(passwords) == 1:
            resource["password"] = next(iter(passwords))
        else:
            resource["ambiguous_access"] = True


@dataclass(slots=True)
class _BotRun:
    """Counters carried across the terms of one bot search."""

    hits: SourceHits
    requests: int
    pages: int
    code: str | None
    retry_at: int | None
    recognized: bool
    truncated: bool


def _status(code: str | None, recognized: bool, truncated: bool) -> str:
    if truncated or recognized and code:
        return "partial"
    if code in _NOT_CONFIGURED:
        return "not_configured"
    if code in _UNSUPPORTED:
        return "unsupported"
    return "failed" if code else "success"


class SiteBotSource(PagedSearchSource):
    def __init__(
        self,
        source_id: str,
        bot_username: str | None,
        telegram: _Telegram | None,
        generation: int | None,
        config: SearchConfig,
        normalizer: ResourceNormalizer,
    ) -> None:
        self.source_id = source_id
        self.bot_username = (bot_username or "").strip().removeprefix("@")
        self.telegram, self.generation = telegram, generation
        self.config, self.normalizer = config, normalizer

    async def unlock_ready(self) -> bool:
        return False

    async def discover_pages(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int, progress: PageProgress | None) -> SourceOutcome:
        if not _HANDLE.fullmatch(self.bot_username):
            return source_status(self.source_id, "not_configured", "SEARCH_BOT_NOT_CONFIGURED")
        outcome = await self._discover(query, keywords, deadline_ms, progress)
        return replace(outcome, user_entry_url=f"https://t.me/{self.bot_username}")

    async def _discover(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int, progress: PageProgress | None) -> SourceOutcome:
        telegram, generation = self.telegram, self.generation
        if telegram is None or generation is None:
            return source_status(self.source_id, "not_configured", "SEARCH_AUTH_REQUIRED")
        words = keywords or QueryPlanner.build(query, self.config.max_keywords)
        terms = tuple(dict.fromkeys(term for word in words[: self.config.max_keywords] if (term := public_search_term(word)) and not term.startswith("/")))
        if not terms:
            return source_status(self.source_id, "unsupported", "SITE_BOT_SEARCH_COMMAND_UNAVAILABLE")
        if await telegram.generation() != generation:
            return source_status(self.source_id, "failed", "SESSION_IDENTITY_CHANGED")

        saved = resume_stream(progress, self.source_id)
        run = _BotRun(
            SourceHits(query, self.config.max_hits, saved.outcome.hits),
            saved.outcome.requests,
            saved.outcome.pages,
            saved.outcome.error_code,
            None,
            saved.position.recognized,
            saved.outcome.truncated,
        )
        for word in range(saved.position.keyword, len(terms)):
            stop = await self._search_term(run, telegram, generation, query, terms[word], word, deadline_ms, progress)
            if isinstance(stop, SourceOutcome):
                return stop
            if stop:
                break
        found = run.hits.values()
        run.truncated |= run.hits.clipped_rejections
        if found and await telegram.generation() != generation:
            return SourceOutcome(self.source_id, "failed", (), run.requests, run.pages, False, "SESSION_IDENTITY_CHANGED", None, {})
        if not run.recognized and not run.code:
            run.code = _UNRECOGNIZED
        return SourceOutcome(
            self.source_id, _status(run.code, run.recognized, run.truncated), found, run.requests, run.pages, run.truncated, run.code, run.retry_at, {}
        )

    async def _search_term(
        self,
        run: _BotRun,
        telegram: _Telegram,
        generation: int,
        query: SearchQuery,
        term: str,
        word: int,
        deadline_ms: int,
        progress: PageProgress | None,
    ) -> bool | SourceOutcome:
        """Search one term; return True to stop the term loop or an outcome to return as-is."""
        left = (deadline_ms - wall_time_ms()) / 1000
        if left <= 0:
            run.code, run.truncated = "SEARCH_BUDGET_EXCEEDED", True
            return True
        if progress:
            await progress.attempt()
        try:
            run.requests += 1
            async with asyncio.timeout(min(left, self.config.request_timeout_seconds)):
                replies = await telegram.search_bot(generation, self.bot_username, term, _REPLY_LIMIT)
            if await telegram.generation() != generation:
                raise MediaWorkflowError("SESSION_IDENTITY_CHANGED", "Telegram search session changed")
        except TimeoutError:
            run.code, run.truncated = "TELEGRAM_BOT_SEARCH_TIMEOUT", True
            return True
        except MediaWorkflowError as exc:
            if exc.code == "SESSION_IDENTITY_CHANGED":
                return SourceOutcome(self.source_id, "failed", (), run.requests, run.pages, False, exc.code, None, {})
            run.code = exc.code
            delay = (exc.details or {}).get("retry_at_ms")
            run.retry_at = delay if type(delay) is int else None
            return True
        run.pages += 1
        clipped, processed, reason = await self._collect(run.hits, replies[:_REPLY_LIMIT], query, term, run.pages, deadline_ms)
        run.recognized |= processed or not replies
        run.code = run.code or reason
        if clipped:
            run.code, run.truncated = reason, True
            return True
        if reason in _GATE_CODES and not processed:
            return True
        if len(replies) >= _REPLY_LIMIT:
            run.code, run.truncated = run.code or "SEARCH_HIT_BUDGET_EXCEEDED", True
        run.truncated |= run.hits.clipped_rejections
        if progress:
            outcome = SourceOutcome(
                self.source_id,
                _status(run.code, run.recognized, run.truncated),
                run.hits.values(),
                run.requests,
                run.pages,
                run.truncated,
                run.code,
                run.retry_at,
                {},
                f"https://t.me/{self.bot_username}",
            )
            await progress.save(SearchPosition(keyword=word + 1, recognized=run.recognized), outcome)
        return False

    async def _collect(
        self, hits: SourceHits, replies: tuple[TelegramBotResult, ...], query: SearchQuery, term: str, page: int, deadline_ms: int
    ) -> tuple[bool, bool, str | None]:
        recognized = False
        code = None
        for reply in replies:
            if len(reply.text) > _TEXT_LIMIT or len(reply.links) > _REPLY_LIMIT:
                code = code or "SEARCH_RESPONSE_TOO_LARGE"
                continue
            if is_empty_search_notice(reply.text) and not reply.links:
                recognized = True
                continue
            provenance = ResourceProvenance(self.source_id, term, self.bot_username, sha256(str(reply.result_id).encode()).hexdigest()[:32], page, None)
            resources, notice = _displayed_resources(reply)
            code = code or notice
            valid_reply = False
            for resource in resources:
                left = (deadline_ms - wall_time_ms()) / 1000
                if left <= 0:
                    return True, recognized, "SEARCH_BUDGET_EXCEEDED"
                try:
                    async with asyncio.timeout(left):
                        hit = await self.normalizer.normalize(resource["url"], resource["title"], resource["password"], query, provenance)
                except TimeoutError:
                    return True, recognized, "SEARCH_BUDGET_EXCEEDED"
                except MediaWorkflowError as exc:
                    if exc.code != "RESOURCE_LINK_UNSUPPORTED":
                        code = code or exc.code
                    continue
                if resource.get("ambiguous_access"):
                    hit = replace(hit, access_state="unsupported")
                    code = code or "SITE_BOT_ACCESS_CODE_AMBIGUOUS"
                valid_reply = recognized = True
                if not hits.add(hit):
                    return True, recognized, "SEARCH_HIT_BUDGET_EXCEEDED"
            if not valid_reply:
                code = code or _UNRECOGNIZED
        return False, recognized, code
