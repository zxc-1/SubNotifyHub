from __future__ import annotations

import asyncio
from typing import Any

from core.exceptions.base import ExternalServiceError
from core.logging import get_biz_logger
from core.suppress import suppress
from web_access.models import AccessPolicy, PageRequest

from .cloak_challenge_state import ChallengeResolutionState
from .cloak_support import (
    RECOVERABLE_BROWSER_EXCEPTIONS,
    RECOVERABLE_OWNER_EXCEPTIONS,
    challenge_timeout_ms,
    maybe_await,
    read_page_payload,
)
from .common import ADULT_GATE_SELECTORS, looks_like_adult_gate_payload

biz = get_biz_logger(__name__)

ADULT_GATE_RECOVERABLE_EXCEPTIONS = (ExternalServiceError,) + RECOVERABLE_BROWSER_EXCEPTIONS


class CloakNavigationOwner:
    async def maybe_pass_adult_gate(self, page: Any, *, timeout_ms: int) -> tuple[bool, str | None]:
        for selector in ADULT_GATE_SELECTORS:
            try:
                locator = page.locator(selector)
                count = await maybe_await(locator.count()) if hasattr(locator, "count") else 0
                if int(count or 0) <= 0:
                    continue
                target = getattr(locator, "first", locator)
                await maybe_await(target.click(timeout=min(timeout_ms, 8_000)))
                if hasattr(page, "wait_for_load_state"):
                    try:
                        await maybe_await(page.wait_for_load_state("domcontentloaded", timeout=min(timeout_ms, 15_000)))
                    except RECOVERABLE_OWNER_EXCEPTIONS as exc:
                        suppress(site="web_access/cloak_backend:adult_gate_wait_for_load", exc=exc, fallback=None)
                if hasattr(page, "wait_for_timeout"):
                    await maybe_await(page.wait_for_timeout(600))
                else:
                    await asyncio.sleep(0.6)
                return True, selector
            except RECOVERABLE_OWNER_EXCEPTIONS:
                continue
        return False, None

    async def navigate_page(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> tuple[bool, bool]:
        goto_kwargs: dict[str, Any] = {
            "timeout": challenge_timeout_ms(request, policy),
            "wait_until": cfg.get("wait_until", "domcontentloaded"),
        }
        if request.referer:
            goto_kwargs["referer"] = str(request.referer)
        await page.goto(request.url, **goto_kwargs)

        network_idle_wait_attempted = bool(cfg.get("network_idle") and hasattr(page, "wait_for_load_state"))
        network_idle_wait_timed_out = False
        if network_idle_wait_attempted:
            try:
                await maybe_await(page.wait_for_load_state("networkidle", timeout=challenge_timeout_ms(request, policy)))
            except RECOVERABLE_OWNER_EXCEPTIONS:
                network_idle_wait_timed_out = True

        post_challenge_wait_ms = int(cfg.get("post_challenge_wait_ms", 0) or 0)
        if post_challenge_wait_ms:
            if hasattr(page, "wait_for_timeout"):
                await maybe_await(page.wait_for_timeout(post_challenge_wait_ms))
            else:
                await asyncio.sleep(post_challenge_wait_ms / 1000.0)
        return network_idle_wait_attempted, network_idle_wait_timed_out

    async def maybe_handle_adult_gate(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        html: str | None,
        text: str | None,
        title: str | None,
        maybe_pass_adult_gate: Any = None,
    ) -> tuple[str | None, str | None, str | None, bool, bool, str | None]:
        adult_gate_detected = looks_like_adult_gate_payload(html=html, text=text, title=title)
        adult_gate_passed = False
        adult_gate_selector: str | None = None
        gate_runner = maybe_pass_adult_gate or self.maybe_pass_adult_gate
        if adult_gate_detected:
            try:
                adult_gate_passed, adult_gate_selector = await gate_runner(
                    page,
                    timeout_ms=challenge_timeout_ms(request, policy),
                )
            except ADULT_GATE_RECOVERABLE_EXCEPTIONS as exc:
                biz.warn_once(
                    "⚠️ adult gate 处理已降级：验证页处理失败，已返回未通过状态。",
                    key="web_access:adult_gate_degraded",
                    site="cloak_backend._maybe_handle_adult_gate",
                    reason=type(exc).__name__,
                )
                return html, text, title, True, False, None
            if adult_gate_passed:
                html, text, title = await read_page_payload(
                    page,
                    timeout_ms=challenge_timeout_ms(request, policy),
                )
        return html, text, title, adult_gate_detected, adult_gate_passed, adult_gate_selector

    async def wait_for_selector_if_needed(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        challenge_state: ChallengeResolutionState,
    ) -> tuple[bool, str | None, bool]:
        selector_found = False
        selector_wait_error: str | None = None
        selector_wait_attempted = False
        if request.wait_selector and (not challenge_state.challenge_detected or challenge_state.challenge_resolved):
            selector_wait_attempted = True
            try:
                await maybe_await(page.wait_for_selector(request.wait_selector, timeout=challenge_timeout_ms(request, policy)))
                selector_found = True
            except RECOVERABLE_OWNER_EXCEPTIONS as exc:
                selector_wait_error = type(exc).__name__
        return selector_found, selector_wait_error, selector_wait_attempted

    async def settle_and_read_page(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> tuple[str | None, str | None, str | None]:
        settle_delay_ms = int(cfg.get("settle_delay_ms", 0) or 0)
        if settle_delay_ms:
            if hasattr(page, "wait_for_timeout"):
                await maybe_await(page.wait_for_timeout(settle_delay_ms))
            else:
                await asyncio.sleep(settle_delay_ms / 1000.0)
        return await read_page_payload(page, timeout_ms=challenge_timeout_ms(request, policy))

    @staticmethod
    def page_failure_diagnostics(
        *,
        page: Any,
        request: PageRequest,
        html: str | None,
        text: str | None,
        title: str | None,
    ) -> dict[str, Any]:
        return {
            "final_url": getattr(page, "url", request.url),
            "title": title,
            "html": html,
            "text": text,
        }
