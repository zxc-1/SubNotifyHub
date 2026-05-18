from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from core.suppress import suppress
from crawler.utils.anti_bot import looks_like_challenge
from web_access.models import AccessPolicy, PageRequest

from .cloak_support import (
    RECOVERABLE_OWNER_EXCEPTIONS,
    challenge_timeout_ms,
    maybe_await,
    read_page_payload,
)


def _is_reload_abort_after_clearance(exc: BaseException) -> bool:
    message = str(exc or "").lower()
    return "net::err_aborted" in message or "frame was detached" in message


_VERIFY_SELECTORS = (
    "input[value='Verify you are human']",
    "#challenge-stage button",
    "#challenge-form button",
    "#turnstile-wrapper",
    "iframe[src*='turnstile']",
)

_FRAME_VERIFY_SELECTORS = (
    "#turnstile",
    "input[type='checkbox']",
    "label.ctp-checkbox-label",
    "input[value='Verify you are human']",
)

_TURNSTILE_TOKEN_SELECTOR = "input[name='cf-turnstile-response']"

_CHALLENGE_MARKERS = (
    "turnstile",
    "challenge-platform",
    "cf-challenge",
    "challenge-spinner",
    "security verification",
)

_STRONG_CHALLENGE_MARKERS = (
    "just a moment",
    "attention required",
    "cf-chl",
    "verify you are human",
    "human verification",
    "g-recaptcha",
    "hcaptcha",
    "recaptcha",
)


@dataclass(slots=True)
class ChallengeTraceState:
    pat_challenge_seen: bool = False
    pat_statuses: list[int] = field(default_factory=list)
    challenge_console_messages: list[str] = field(default_factory=list)
    challenge_response_urls: list[str] = field(default_factory=list)
    challenge_request_failures: list[dict[str, str]] = field(default_factory=list)
    challenge_platform_seen: bool = False

    def to_metadata(self) -> dict[str, Any]:
        return {
            "pat_challenge_seen": self.pat_challenge_seen,
            "pat_statuses": list(self.pat_statuses),
            "challenge_console_messages": list(self.challenge_console_messages),
            "challenge_response_urls": list(self.challenge_response_urls),
            "challenge_request_failures": list(self.challenge_request_failures),
            "challenge_platform_seen": self.challenge_platform_seen,
        }


@dataclass(slots=True)
class ChallengeResolutionState:
    html: str | None
    text: str | None
    title: str | None
    challenge_detected: bool
    challenge_resolved: bool
    challenge_clearance_seen: bool
    challenge_reload_attempted: bool
    challenge_wait_attempted: bool
    challenge_click_attempts: int
    challenge_click_methods: list[str]
    challenge_title_before: str | None
    challenge_title_after: str | None
    turnstile_token: str | None
    turnstile_token_source: str | None
    turnstile_iframe_seen: bool
    challenge_frame_count: int

    def to_metadata(self) -> dict[str, Any]:
        return {
            "challenge_detected": self.challenge_detected,
            "challenge_resolved": self.challenge_resolved,
            "challenge_clearance_seen": self.challenge_clearance_seen,
            "challenge_reload_attempted": self.challenge_reload_attempted,
            "challenge_wait_attempted": self.challenge_wait_attempted,
            "challenge_click_attempts": self.challenge_click_attempts,
            "challenge_click_methods": list(self.challenge_click_methods),
            "challenge_title_before": self.challenge_title_before,
            "challenge_title_after": self.challenge_title_after,
            "turnstile_token": self.turnstile_token,
            "turnstile_token_source": self.turnstile_token_source,
            "turnstile_iframe_seen": self.turnstile_iframe_seen,
            "challenge_frame_count": self.challenge_frame_count,
        }


def _attr_as_string(target: Any, attr: str) -> str:
    value = getattr(target, attr, "")
    if callable(value):
        try:
            value = value()
        except RECOVERABLE_OWNER_EXCEPTIONS:
            value = ""
    return str(value or "")


def _response_status(response: Any) -> int | None:
    value = getattr(response, "status", None)
    if callable(value):
        try:
            value = value()
        except RECOVERABLE_OWNER_EXCEPTIONS:
            value = None
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _request_failure_text(request: Any) -> str:
    failure = getattr(request, "failure", None)
    if callable(failure):
        try:
            failure = failure()
        except RECOVERABLE_OWNER_EXCEPTIONS:
            failure = None
    if isinstance(failure, dict):
        return str(failure.get("errorText") or "")
    return str(failure or "")


def _attach_trace_handler(page: Any, event: str, handler: Any, *, site: str) -> None:
    try:
        page.on(event, handler)
    except RECOVERABLE_OWNER_EXCEPTIONS as exc:
        suppress(site=site, exc=exc, fallback=None)


def append_recent(items: list[Any], value: Any, *, limit: int = 12) -> None:
    items.append(value)
    if len(items) > limit:
        del items[:-limit]


def build_challenge_trace(page: Any) -> ChallengeTraceState:
    trace = ChallengeTraceState()
    if page is None or not hasattr(page, "on"):
        return trace

    def _on_console(message: Any) -> None:
        text = _attr_as_string(message, "text").strip()
        if not text:
            return
        append_recent(trace.challenge_console_messages, text)
        if "private access token" in text.lower():
            trace.pat_challenge_seen = True

    def _on_response(response: Any) -> None:
        url = _attr_as_string(response, "url")
        if not url:
            return
        lowered = url.lower()
        if "challenge-platform" in lowered or "turnstile" in lowered or "cloudflare" in lowered:
            trace.challenge_platform_seen = True
            append_recent(trace.challenge_response_urls, url)
        if "/pat/" not in lowered:
            return
        trace.pat_challenge_seen = True
        status = _response_status(response)
        if status is not None:
            append_recent(trace.pat_statuses, status)

    def _on_request_failed(request: Any) -> None:
        url = _attr_as_string(request, "url")
        failure = _request_failure_text(request).strip()
        if not url and not failure:
            return
        append_recent(trace.challenge_request_failures, {"url": url, "failure": failure})

    _attach_trace_handler(
        page,
        "console",
        _on_console,
        site="web_access/cloak_backend:attach_console_handler",
    )
    _attach_trace_handler(
        page,
        "response",
        _on_response,
        site="web_access/cloak_backend:attach_response_handler",
    )
    _attach_trace_handler(
        page,
        "requestfailed",
        _on_request_failed,
        site="web_access/cloak_backend:attach_requestfailed_handler",
    )
    return trace


class CloakChallengeOwner:
    @staticmethod
    def host_from_url(value: str) -> str:
        try:
            return str(urlparse(str(value or "")).hostname or "").strip().lower()
        except (AttributeError, TypeError, ValueError):
            return ""

    @staticmethod
    def host_matches(cookie_domain: str, host: str) -> bool:
        dom = str(cookie_domain or "").strip().lstrip(".").lower()
        tgt = str(host or "").strip().lstrip(".").lower()
        if not dom or not tgt:
            return False
        return dom == tgt or tgt.endswith("." + dom) or dom.endswith("." + tgt)

    @staticmethod
    def looks_like_challenge_payload(*, html: str | None, text: str | None, title: str | None) -> bool:
        haystack = " ".join(part for part in (title, text, html) if part).lower()
        if any(marker in haystack for marker in _STRONG_CHALLENGE_MARKERS):
            return True
        if "challenge" in haystack and "cloudflare" in haystack:
            return True
        if "attention required" in haystack and "cloudflare" in haystack:
            return True
        if any(marker in haystack for marker in _CHALLENGE_MARKERS):
            return True
        if looks_like_challenge(haystack) and len(haystack) >= 200:
            return True
        return False

    def build_challenge_trace(self, page: Any) -> ChallengeTraceState:
        return build_challenge_trace(page)

    async def context_cookies(self, context: Any) -> list[dict[str, Any]]:
        if context is None or not hasattr(context, "cookies"):
            return []
        try:
            cookies = await maybe_await(context.cookies())
        except RECOVERABLE_OWNER_EXCEPTIONS:
            return []
        return cookies if isinstance(cookies, list) else []

    async def has_clearance_cookie(self, context: Any, *, host: str) -> bool:
        cookies = await self.context_cookies(context)
        for cookie in cookies:
            if not isinstance(cookie, dict):
                continue
            if str(cookie.get("name") or "").strip().lower() != "cf_clearance":
                continue
            if self.host_matches(str(cookie.get("domain") or ""), host):
                return True
        return False

    @staticmethod
    async def locator_count(locator: Any) -> int:
        if locator is None or not hasattr(locator, "count"):
            return 0
        try:
            value = await maybe_await(locator.count())
        except RECOVERABLE_OWNER_EXCEPTIONS:
            return 0
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def target_name(target: Any) -> str:
        name = getattr(target, "name", None)
        if isinstance(name, str) and name.strip():
            return name.strip()
        url = getattr(target, "url", None)
        if isinstance(url, str) and url.strip():
            return url.strip()
        return target.__class__.__name__.lower()

    def iter_frames(self, page: Any) -> list[Any]:
        raw = getattr(page, "frames", None)
        if raw is None:
            return []
        frames = raw() if callable(raw) else raw
        if not isinstance(frames, (list, tuple)):
            return []
        return [frame for frame in frames if frame is not None]

    async def click_target_selectors(
        self,
        target: Any,
        *,
        selectors: tuple[str, ...],
        timeout_ms: int,
        label: str,
    ) -> tuple[int, list[str]]:
        click_attempts = 0
        click_methods: list[str] = []
        if target is None or not hasattr(target, "locator"):
            return click_attempts, click_methods
        for selector in selectors:
            try:
                locator = target.locator(selector)
            except RECOVERABLE_OWNER_EXCEPTIONS:
                continue
            if await self.locator_count(locator) <= 0:
                continue
            try:
                await maybe_await(locator.click(timeout=min(timeout_ms, 1_500)))
                click_attempts += 1
                click_methods.append(f"{label}:{selector}")
                return click_attempts, click_methods
            except RECOVERABLE_OWNER_EXCEPTIONS:
                continue
        return click_attempts, click_methods

    async def extract_turnstile_token_from_target(self, target: Any, *, label: str) -> tuple[str | None, str | None]:
        if target is None or not hasattr(target, "locator"):
            return None, None
        try:
            locator = target.locator(_TURNSTILE_TOKEN_SELECTOR)
        except RECOVERABLE_OWNER_EXCEPTIONS:
            return None, None
        if await self.locator_count(locator) <= 0:
            return None, None
        if not hasattr(locator, "get_attribute"):
            return None, None
        try:
            value = await maybe_await(locator.get_attribute("value"))
        except RECOVERABLE_OWNER_EXCEPTIONS:
            return None, None
        token = str(value or "").strip()
        if not token:
            return None, None
        return token, f"{label}:{_TURNSTILE_TOKEN_SELECTOR}"

    async def extract_turnstile_token(self, page: Any) -> tuple[str | None, str | None]:
        token, source = await self.extract_turnstile_token_from_target(page, label="page")
        if token:
            return token, source
        for frame in self.iter_frames(page):
            frame_label = f"frame:{self.target_name(frame)}"
            token, source = await self.extract_turnstile_token_from_target(frame, label=frame_label)
            if token:
                return token, source
        return None, None

    async def turnstile_iframe_seen(self, page: Any) -> bool:
        if page is None or not hasattr(page, "locator"):
            return False
        try:
            locator = page.locator("iframe[src*='turnstile']")
        except RECOVERABLE_OWNER_EXCEPTIONS:
            locator = None
        if locator is not None and await self.locator_count(locator) > 0:
            return True
        for frame in self.iter_frames(page):
            if "turnstile" in self.target_name(frame).lower():
                return True
        return False

    async def click_verify_widget(self, page: Any, *, timeout_ms: int, cfg: dict[str, Any]) -> tuple[int, list[str]]:
        if not bool(cfg.get("challenge_click_verify", True)):
            return 0, []

        click_attempts, click_methods = await self.click_target_selectors(
            page,
            selectors=_VERIFY_SELECTORS,
            timeout_ms=timeout_ms,
            label="locator",
        )
        if click_attempts:
            return click_attempts, click_methods

        for frame in self.iter_frames(page):
            frame_attempts, frame_methods = await self.click_target_selectors(
                frame,
                selectors=_FRAME_VERIFY_SELECTORS,
                timeout_ms=timeout_ms,
                label=f"frame:{self.target_name(frame)}",
            )
            click_attempts += frame_attempts
            click_methods.extend(frame_methods)
            if frame_attempts:
                return click_attempts, click_methods

        keyboard = getattr(page, "keyboard", None)
        if keyboard is None or not hasattr(keyboard, "press"):
            return click_attempts, click_methods

        try:
            if hasattr(page, "evaluate"):
                await maybe_await(
                    page.evaluate(
                        """
                        () => {
                            const existing = document.getElementById('__web_access_verify_focus__');
                            if (existing) {
                                existing.focus();
                                return;
                            }
                            const el = document.createElement('button');
                            el.id = '__web_access_verify_focus__';
                            el.style.position = 'fixed';
                            el.style.top = '0';
                            el.style.left = '0';
                            el.style.opacity = '0';
                            document.body.prepend(el);
                            el.focus();
                        }
                        """
                    )
                )
        except RECOVERABLE_OWNER_EXCEPTIONS as exc:
            suppress(site="web_access/cloak_backend:prime_keyboard_verify_focus", exc=exc, fallback=None)

        start_tabs = max(1, int(cfg.get("challenge_verify_tabs") or 1))
        end_tabs = max(start_tabs, int(cfg.get("challenge_verify_max_tabs") or 3))
        for tab_count in range(start_tabs, end_tabs + 1):
            try:
                for _ in range(tab_count):
                    await maybe_await(keyboard.press("Tab"))
                await maybe_await(keyboard.press("Space"))
                click_attempts += 1
                click_methods.append(f"keyboard:{tab_count}")
                return click_attempts, click_methods
            except RECOVERABLE_OWNER_EXCEPTIONS:
                continue
        return click_attempts, click_methods

    async def initial_challenge_state(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> ChallengeResolutionState:
        del cfg
        timeout_ms = challenge_timeout_ms(request, policy)
        html, text, title = await read_page_payload(page, timeout_ms=timeout_ms)
        token, token_source = await self.extract_turnstile_token(page)
        challenge_detected = self.looks_like_challenge_payload(html=html, text=text, title=title)
        return ChallengeResolutionState(
            html=html,
            text=text,
            title=title,
            challenge_detected=challenge_detected,
            challenge_resolved=not challenge_detected,
            challenge_clearance_seen=False,
            challenge_reload_attempted=False,
            challenge_wait_attempted=challenge_detected,
            challenge_click_attempts=0,
            challenge_click_methods=[],
            challenge_title_before=title,
            challenge_title_after=title,
            turnstile_token=token,
            turnstile_token_source=token_source,
            turnstile_iframe_seen=await self.turnstile_iframe_seen(page),
            challenge_frame_count=len(self.iter_frames(page)),
        )

    async def wait_for_challenge_poll(self, page: Any, *, poll_interval_ms: int, challenge_wait_ms: int) -> None:
        if hasattr(page, "wait_for_timeout"):
            await maybe_await(page.wait_for_timeout(poll_interval_ms))
        else:
            await asyncio.sleep(poll_interval_ms / 1000.0)
        if not hasattr(page, "wait_for_load_state"):
            return
        try:
            await maybe_await(page.wait_for_load_state("domcontentloaded", timeout=min(1_500, challenge_wait_ms)))
        except RECOVERABLE_OWNER_EXCEPTIONS as exc:
            suppress(site="web_access/cloak_backend:challenge_wait_for_load", exc=exc, fallback=None)

    async def refresh_challenge_state(self, page: Any, *, timeout_ms: int, state: ChallengeResolutionState) -> None:
        state.html, state.text, state.title = await read_page_payload(page, timeout_ms=timeout_ms)
        token, token_source = await self.extract_turnstile_token(page)
        if token:
            state.turnstile_token = token
            state.turnstile_token_source = token_source
        state.challenge_title_after = state.title

    async def maybe_reload_after_clearance(
        self,
        *,
        page: Any,
        cfg: dict[str, Any],
        timeout_ms: int,
        reload_on_clearance: bool,
        state: ChallengeResolutionState,
    ) -> None:
        if not state.challenge_clearance_seen or not reload_on_clearance or state.challenge_reload_attempted or not hasattr(page, "reload"):
            return
        state.challenge_reload_attempted = True
        try:
            await maybe_await(
                page.reload(
                    wait_until=cfg.get("wait_until", "domcontentloaded"),
                    timeout=min(max(timeout_ms, 3_000), 12_000),
                )
            )
        except RECOVERABLE_OWNER_EXCEPTIONS as exc:
            if _is_reload_abort_after_clearance(exc):
                return
            suppress(site="web_access/cloak_backend:reload_after_clearance", exc=exc, fallback=None)

    async def challenge_resolution_round(
        self,
        *,
        page: Any,
        context: Any,
        host: str,
        timeout_ms: int,
        challenge_wait_ms: int,
        poll_interval_ms: int,
        max_click_attempts: int,
        reload_on_clearance: bool,
        cfg: dict[str, Any],
        state: ChallengeResolutionState,
    ) -> bool:
        if state.challenge_click_attempts < max_click_attempts:
            attempted, methods = await self.click_verify_widget(page, timeout_ms=timeout_ms, cfg=cfg)
            state.challenge_click_attempts += attempted
            state.challenge_click_methods.extend(methods)
            token, token_source = await self.extract_turnstile_token(page)
            if token:
                state.turnstile_token = token
                state.turnstile_token_source = token_source

        await self.wait_for_challenge_poll(
            page,
            poll_interval_ms=poll_interval_ms,
            challenge_wait_ms=challenge_wait_ms,
        )
        if host and not state.challenge_clearance_seen and await self.has_clearance_cookie(context, host=host):
            state.challenge_clearance_seen = True
        await self.maybe_reload_after_clearance(
            page=page,
            cfg=cfg,
            timeout_ms=timeout_ms,
            reload_on_clearance=reload_on_clearance,
            state=state,
        )
        await self.refresh_challenge_state(page, timeout_ms=timeout_ms, state=state)
        if self.looks_like_challenge_payload(html=state.html, text=state.text, title=state.title):
            return False
        state.challenge_resolved = True
        return True

    async def resolve_challenge(
        self,
        *,
        page: Any,
        context: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> tuple[str | None, str | None, str | None, ChallengeResolutionState]:
        timeout_ms = challenge_timeout_ms(request, policy)
        challenge_wait_ms = max(
            1_000,
            int((request.runtime_hints or {}).get("challenge_wait_ms") or cfg.get("challenge_wait_ms") or timeout_ms),
        )
        poll_interval_ms = max(250, int(cfg.get("challenge_retry_interval_ms") or 700))
        max_click_attempts = max(1, int(cfg.get("challenge_max_verify_clicks") or 3))
        reload_on_clearance = bool(cfg.get("challenge_reload_on_clearance", True))
        host = self.host_from_url(request.url) or self.host_from_url(str(getattr(page, "url", "") or ""))
        state = await self.initial_challenge_state(page=page, request=request, policy=policy, cfg=cfg)
        if not state.challenge_detected:
            return state.html, state.text, state.title, state

        loop = asyncio.get_running_loop()
        deadline = loop.time() + (challenge_wait_ms / 1000.0)

        while loop.time() < deadline:
            if await self.challenge_resolution_round(
                page=page,
                context=context,
                host=host,
                timeout_ms=timeout_ms,
                challenge_wait_ms=challenge_wait_ms,
                poll_interval_ms=poll_interval_ms,
                max_click_attempts=max_click_attempts,
                reload_on_clearance=reload_on_clearance,
                cfg=cfg,
                state=state,
            ):
                break

        return state.html, state.text, state.title, state

    @staticmethod
    def challenge_state_name(challenge_state: ChallengeResolutionState) -> str:
        if challenge_state.challenge_detected and not challenge_state.challenge_resolved:
            return "blocked"
        if challenge_state.challenge_detected:
            return "resolved"
        return "not_detected"
