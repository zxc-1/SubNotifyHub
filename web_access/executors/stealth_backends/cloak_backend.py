from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.exceptions.base import ExternalServiceError
from web_access.internal_stealth import artifact_path
from web_access.models import AccessPolicy, PageRequest
from web_access.sessions import SessionContext

from .base import BaseStealthBackend, StealthRunResult
from .cloak_challenge_state import ChallengeResolutionState, ChallengeTraceState, CloakChallengeOwner
from .cloak_navigation import CloakNavigationOwner
from .cloak_session_runtime import CloakSessionRuntimeOwner
from .cloak_support import (
    RECOVERABLE_BROWSER_EXCEPTIONS,
    CloakEffectiveConfig,
    challenge_timeout_ms,
    maybe_await,
    read_page_payload,
)

NAVIGATION_FAILURE_EXCEPTIONS = (ExternalServiceError,) + RECOVERABLE_BROWSER_EXCEPTIONS
SCREENSHOT_RECOVERABLE_EXCEPTIONS = (RuntimeError,) + RECOVERABLE_BROWSER_EXCEPTIONS


def _cloak_framework_binary_missing(binary_path: Path) -> bool:
    if sys.platform != "darwin":
        return False
    versions_dir = binary_path.parent.parent / "Frameworks" / "Chromium Framework.framework" / "Versions"
    if not versions_dir.exists():
        return True
    for version_dir in versions_dir.iterdir():
        if (version_dir / "Chromium Framework").exists():
            return False
    return True


def _ensure_cloakbrowser_binary_ready() -> str | None:
    if os.getenv("CLOAKBROWSER_BINARY_PATH"):
        return None
    try:
        from cloakbrowser.download import ensure_binary, get_binary_dir
    except Exception:
        return None

    binary_path = Path(ensure_binary())
    if not _cloak_framework_binary_missing(binary_path):
        return str(binary_path)

    binary_dir = get_binary_dir()
    shutil.rmtree(binary_dir, ignore_errors=True)
    repaired_path = Path(ensure_binary())
    if _cloak_framework_binary_missing(repaired_path):
        raise RuntimeError(f"CloakBrowser binary install is incomplete: {repaired_path}")
    return str(repaired_path)


@dataclass(slots=True)
class CloakExecutionTrace:
    challenge_state: str = "not_checked"
    session_state: str = "not_ready"
    navigation_state: str = "not_started"

    def to_metadata(self) -> dict[str, str]:
        return {
            "challenge_state": self.challenge_state,
            "session_state": self.session_state,
            "navigation_state": self.navigation_state,
        }


class CloakBackendRunError(RuntimeError):
    def __init__(self, message: str, *, error_code: str, metadata: dict[str, Any]) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.metadata = metadata


class CloakBrowserStealthBackend(BaseStealthBackend):
    name = "cloakbrowser"

    def __init__(self, *, base_ctx: dict | None = None) -> None:
        super().__init__(base_ctx=base_ctx)
        self._challenge_owner = CloakChallengeOwner()
        self._navigation_owner = CloakNavigationOwner()
        self._session_runtime_owner = CloakSessionRuntimeOwner(
            backend_name=self.name,
            base_ctx=self.base_ctx,
            ensure_binary_ready=_ensure_cloakbrowser_binary_ready,
        )

    async def _maybe_pass_adult_gate(self, page: Any, *, timeout_ms: int) -> tuple[bool, str | None]:
        return await self._navigation_owner.maybe_pass_adult_gate(page, timeout_ms=timeout_ms)

    def _profile_has_materialized_state(self, user_data_dir: str | None) -> bool:
        return self._session_runtime_owner.profile_has_materialized_state(user_data_dir)

    def _merge_launch_args(self, cfg: dict[str, Any], *, first_profile_boot: bool) -> list[str]:
        return self._session_runtime_owner.merge_launch_args(cfg, first_profile_boot=first_profile_boot)

    def _resolve_warmup_url(self, request: PageRequest, cfg: dict[str, Any]) -> str | None:
        return self._session_runtime_owner.resolve_warmup_url(request, cfg)

    def _context_extra_headers(self, headers: dict[str, str] | None) -> dict[str, str]:
        return self._session_runtime_owner.context_extra_headers(headers)

    def _host_from_url(self, value: str) -> str:
        return self._challenge_owner.host_from_url(value)

    def _host_matches(self, cookie_domain: str, host: str) -> bool:
        return self._challenge_owner.host_matches(cookie_domain, host)

    def _looks_like_challenge_payload(self, *, html: str | None, text: str | None, title: str | None) -> bool:
        return self._challenge_owner.looks_like_challenge_payload(html=html, text=text, title=title)

    async def _read_page_payload(self, page: Any, *, timeout_ms: int) -> tuple[str | None, str | None, str | None]:
        return await read_page_payload(page, timeout_ms=timeout_ms)

    async def _context_cookies(self, context: Any) -> list[dict[str, Any]]:
        return await self._challenge_owner.context_cookies(context)

    async def _has_clearance_cookie(self, context: Any, *, host: str) -> bool:
        return await self._challenge_owner.has_clearance_cookie(context, host=host)

    async def _locator_count(self, locator: Any) -> int:
        return await self._challenge_owner.locator_count(locator)

    def _target_name(self, target: Any) -> str:
        return self._challenge_owner.target_name(target)

    def _iter_frames(self, page: Any) -> list[Any]:
        return self._challenge_owner.iter_frames(page)

    async def _click_target_selectors(
        self,
        target: Any,
        *,
        selectors: tuple[str, ...],
        timeout_ms: int,
        label: str,
    ) -> tuple[int, list[str]]:
        return await self._challenge_owner.click_target_selectors(
            target,
            selectors=selectors,
            timeout_ms=timeout_ms,
            label=label,
        )

    async def _extract_turnstile_token_from_target(self, target: Any, *, label: str) -> tuple[str | None, str | None]:
        return await self._challenge_owner.extract_turnstile_token_from_target(target, label=label)

    async def _extract_turnstile_token(self, page: Any) -> tuple[str | None, str | None]:
        return await self._challenge_owner.extract_turnstile_token(page)

    async def _turnstile_iframe_seen(self, page: Any) -> bool:
        return await self._challenge_owner.turnstile_iframe_seen(page)

    def _build_challenge_trace(self, page: Any) -> ChallengeTraceState:
        return self._challenge_owner.build_challenge_trace(page)

    async def _click_verify_widget(self, page: Any, *, timeout_ms: int, cfg: dict[str, Any]) -> tuple[int, list[str]]:
        return await self._challenge_owner.click_verify_widget(page, timeout_ms=timeout_ms, cfg=cfg)

    def _challenge_timeout_ms(self, request: PageRequest, policy: AccessPolicy) -> int:
        return challenge_timeout_ms(request, policy)

    async def _initial_challenge_state(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> ChallengeResolutionState:
        return await self._challenge_owner.initial_challenge_state(page=page, request=request, policy=policy, cfg=cfg)

    async def _wait_for_challenge_poll(self, page: Any, *, poll_interval_ms: int, challenge_wait_ms: int) -> None:
        await self._challenge_owner.wait_for_challenge_poll(
            page,
            poll_interval_ms=poll_interval_ms,
            challenge_wait_ms=challenge_wait_ms,
        )

    async def _refresh_challenge_state(self, page: Any, *, timeout_ms: int, state: ChallengeResolutionState) -> None:
        await self._challenge_owner.refresh_challenge_state(page, timeout_ms=timeout_ms, state=state)

    async def _maybe_reload_after_clearance(
        self,
        *,
        page: Any,
        cfg: dict[str, Any],
        timeout_ms: int,
        reload_on_clearance: bool,
        state: ChallengeResolutionState,
    ) -> None:
        await self._challenge_owner.maybe_reload_after_clearance(
            page=page,
            cfg=cfg,
            timeout_ms=timeout_ms,
            reload_on_clearance=reload_on_clearance,
            state=state,
        )

    async def _challenge_resolution_round(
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
        return await self._challenge_owner.challenge_resolution_round(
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
        )

    async def _resolve_challenge(
        self,
        *,
        page: Any,
        context: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> tuple[str | None, str | None, str | None, ChallengeResolutionState]:
        return await self._challenge_owner.resolve_challenge(
            page=page,
            context=context,
            request=request,
            policy=policy,
            cfg=cfg,
        )

    def _apply_runtime_identity_overrides(self, cfg: dict[str, Any], *, runtime_ctx: dict[str, Any]) -> None:
        self._session_runtime_owner.apply_runtime_identity_overrides(cfg, runtime_ctx=runtime_ctx)

    def _apply_runtime_viewport_overrides(self, cfg: dict[str, Any], *, runtime_ctx: dict[str, Any]) -> None:
        self._session_runtime_owner.apply_runtime_viewport_overrides(cfg, runtime_ctx=runtime_ctx)

    def _apply_headless_override(self, cfg: dict[str, Any], *, runtime_ctx: dict[str, Any]) -> None:
        self._session_runtime_owner.apply_headless_override(cfg, runtime_ctx=runtime_ctx)

    def _effective_config(
        self,
        *,
        session_key: str | None,
        backend_config: dict[str, Any],
        runtime_ctx: dict[str, Any] | None,
    ) -> CloakEffectiveConfig:
        return self._session_runtime_owner.effective_config(
            session_key=session_key,
            backend_config=backend_config,
            runtime_ctx=runtime_ctx,
        )

    async def _create_async_session(
        self,
        *,
        session_key: str | None,
        runtime_ctx: dict[str, Any] | None,
        backend_config: dict[str, Any],
    ) -> tuple[dict[str, Any], Any]:
        return await self._session_runtime_owner.create_async_session(
            session_key=session_key,
            runtime_ctx=runtime_ctx,
            backend_config=backend_config,
        )

    def _build_backend_config(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> dict[str, Any]:
        return self._session_runtime_owner.build_backend_config(request=request, session_ctx=session_ctx, policy=policy)

    def _ensure_runtime_ctx(self, session_ctx: SessionContext) -> dict[str, Any]:
        return self._session_runtime_owner.ensure_runtime_ctx(session_ctx)

    async def _ensure_client_session(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, str], list[str]]:
        return await self._session_runtime_owner.ensure_client_session(
            request=request,
            session_ctx=session_ctx,
            policy=policy,
        )

    def _apply_client_config(
        self,
        *,
        session_ctx: SessionContext,
        client: dict[str, Any],
        cfg: dict[str, Any],
        strategies: list[str],
    ) -> tuple[dict[str, Any], list[str]]:
        return self._session_runtime_owner.apply_client_config(
            session_ctx=session_ctx,
            client=client,
            cfg=cfg,
            strategies=strategies,
        )

    async def _apply_context_headers(self, context: Any, merged_headers: dict[str, str]) -> dict[str, str]:
        return await self._session_runtime_owner.apply_context_headers(context, merged_headers)

    async def _maybe_run_warmup(
        self,
        *,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
        client: dict[str, Any],
        context: Any,
        session_ctx: SessionContext,
    ) -> tuple[bool, str | None]:
        return await self._session_runtime_owner.maybe_run_warmup(
            request=request,
            policy=policy,
            cfg=cfg,
            client=client,
            context=context,
            session_ctx=session_ctx,
        )

    async def _navigate_page(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> tuple[bool, bool]:
        return await self._navigation_owner.navigate_page(page=page, request=request, policy=policy, cfg=cfg)

    async def _maybe_handle_adult_gate(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        html: str | None,
        text: str | None,
        title: str | None,
    ) -> tuple[str | None, str | None, str | None, bool, bool, str | None]:
        return await self._navigation_owner.maybe_handle_adult_gate(
            page=page,
            request=request,
            policy=policy,
            html=html,
            text=text,
            title=title,
            maybe_pass_adult_gate=self._maybe_pass_adult_gate,
        )

    async def _wait_for_selector_if_needed(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        challenge_state: ChallengeResolutionState,
    ) -> tuple[bool, str | None, bool]:
        return await self._navigation_owner.wait_for_selector_if_needed(
            page=page,
            request=request,
            policy=policy,
            challenge_state=challenge_state,
        )

    async def _settle_and_read_page(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> tuple[str | None, str | None, str | None]:
        return await self._navigation_owner.settle_and_read_page(
            page=page,
            request=request,
            policy=policy,
            cfg=cfg,
        )

    async def _capture_context_state(
        self,
        *,
        context: Any,
        page: Any,
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None, str | None]:
        return await self._session_runtime_owner.capture_context_state(context=context, page=page)

    def _sync_client_snapshot(
        self,
        *,
        client: dict[str, Any],
        session_ctx: SessionContext,
        cookies: list[dict[str, Any]],
        storage_state: dict[str, Any] | None,
        user_agent: str | None,
    ) -> None:
        self._session_runtime_owner.sync_client_snapshot(
            client=client,
            session_ctx=session_ctx,
            cookies=cookies,
            storage_state=storage_state,
            user_agent=user_agent,
        )

    async def _preheat_context(
        self,
        *,
        context: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> bool:
        return await self._session_runtime_owner.preheat_context(
            context=context,
            request=request,
            policy=policy,
            cfg=cfg,
        )

    def _page_failure_diagnostics(
        self,
        *,
        page: Any,
        request: PageRequest,
        html: str | None,
        text: str | None,
        title: str | None,
    ) -> dict[str, Any]:
        return self._navigation_owner.page_failure_diagnostics(
            page=page,
            request=request,
            html=html,
            text=text,
            title=title,
        )

    def _challenge_state_name(self, challenge_state: ChallengeResolutionState) -> str:
        return self._challenge_owner.challenge_state_name(challenge_state)

    @staticmethod
    def _build_run_metadata(
        *,
        client: dict[str, Any],
        cfg: dict[str, Any],
        strategies: list[str],
        user_agent: str | None,
        context_headers: dict[str, str],
        selector_found: bool,
        selector_wait_error: str | None,
        selector_wait_attempted: bool,
        network_idle_wait_attempted: bool,
        network_idle_wait_timed_out: bool,
        warmup_performed: bool,
        warmup_error: str | None,
    ) -> dict[str, Any]:
        return {
            "engine": "cloakbrowser",
            "internal_strategies": strategies,
            "configured_user_agent": cfg.get("user_agent"),
            "use_network_user_agent": bool(cfg.get("use_network_user_agent", True)),
            "resolved_user_agent": user_agent,
            "applied_headers": sorted(key for key in ("Accept-Language", "DNT", "Upgrade-Insecure-Requests") if key in context_headers),
            "selector_found": selector_found,
            "selector_wait_error": selector_wait_error,
            "selector_wait_attempted": selector_wait_attempted,
            "network_idle_wait_attempted": network_idle_wait_attempted,
            "network_idle_wait_timed_out": network_idle_wait_timed_out,
            "persistent_context": bool(client.get("persistent_context")),
            "launch_args": list(client.get("launch_args") or []),
            "warmup_performed": warmup_performed,
            "warmup_error": warmup_error,
        }

    @staticmethod
    def _build_failure_metadata(
        *,
        error_code: str,
        failure_stage: str,
        execution_trace: CloakExecutionTrace,
        failure_reason: str | None = None,
        screenshot: str | None = None,
        extra_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "error_code": error_code,
            "failure_stage": failure_stage,
            **execution_trace.to_metadata(),
        }
        if failure_reason:
            metadata["failure_reason"] = failure_reason
        if screenshot is not None:
            metadata["screenshot"] = screenshot
        if extra_metadata:
            metadata.update(extra_metadata)
        return metadata

    def _build_challenge_blocked_result(
        self,
        *,
        page: Any,
        request: PageRequest,
        client: dict[str, Any],
        cfg: dict[str, Any],
        strategies: list[str],
        user_agent: str | None,
        context_headers: dict[str, str],
        warmup_performed: bool,
        warmup_error: str | None,
        network_idle_wait_attempted: bool,
        network_idle_wait_timed_out: bool,
        html: str | None,
        text: str | None,
        title: str | None,
        execution_trace: CloakExecutionTrace,
        challenge_trace: ChallengeTraceState,
        challenge_state: ChallengeResolutionState,
    ) -> StealthRunResult:
        metadata = self._build_run_metadata(
            client=client,
            cfg=cfg,
            strategies=strategies,
            user_agent=user_agent,
            context_headers=context_headers,
            selector_found=False,
            selector_wait_error=None,
            selector_wait_attempted=False,
            network_idle_wait_attempted=network_idle_wait_attempted,
            network_idle_wait_timed_out=network_idle_wait_timed_out,
            warmup_performed=warmup_performed,
            warmup_error=warmup_error,
        )
        metadata.update(
            {
                "adult_gate_detected": False,
                "adult_gate_passed": False,
                "adult_gate_selector": None,
                "cf_mitigated": "challenge",
            }
        )
        metadata.update(
            self._build_failure_metadata(
                error_code="challenge_blocked",
                failure_stage="challenge",
                execution_trace=execution_trace,
                extra_metadata=self._page_failure_diagnostics(
                    page=page,
                    request=request,
                    html=html,
                    text=text,
                    title=title,
                ),
            )
        )
        metadata.update(challenge_trace.to_metadata())
        metadata.update(challenge_state.to_metadata())
        return StealthRunResult(
            final_url=getattr(page, "url", request.url),
            status=403,
            html=html,
            text=text,
            title=title,
            transport_ok=False,
            raw=client,
            metadata=metadata,
        )

    def _build_success_result(
        self,
        *,
        page: Any,
        request: PageRequest,
        client: dict[str, Any],
        cfg: dict[str, Any],
        strategies: list[str],
        user_agent: str | None,
        context_headers: dict[str, str],
        warmup_performed: bool,
        warmup_error: str | None,
        network_idle_wait_attempted: bool,
        network_idle_wait_timed_out: bool,
        selector_found: bool,
        selector_wait_error: str | None,
        selector_wait_attempted: bool,
        adult_gate_detected: bool,
        adult_gate_passed: bool,
        adult_gate_selector: str | None,
        html: str | None,
        text: str | None,
        title: str | None,
        challenge_trace: ChallengeTraceState,
        challenge_state: ChallengeResolutionState,
    ) -> StealthRunResult:
        metadata = self._build_run_metadata(
            client=client,
            cfg=cfg,
            strategies=strategies,
            user_agent=user_agent,
            context_headers=context_headers,
            selector_found=selector_found,
            selector_wait_error=selector_wait_error,
            selector_wait_attempted=selector_wait_attempted,
            network_idle_wait_attempted=network_idle_wait_attempted,
            network_idle_wait_timed_out=network_idle_wait_timed_out,
            warmup_performed=warmup_performed,
            warmup_error=warmup_error,
        )
        metadata.update(
            {
                "adult_gate_detected": adult_gate_detected,
                "adult_gate_passed": adult_gate_passed,
                "adult_gate_selector": adult_gate_selector,
            }
        )
        metadata.update(challenge_trace.to_metadata())
        metadata.update(challenge_state.to_metadata())
        return StealthRunResult(
            final_url=getattr(page, "url", request.url),
            status=None,
            html=html,
            text=text,
            title=title,
            transport_ok=True,
            raw=client,
            metadata=metadata,
        )

    async def run(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> StealthRunResult:
        client, cfg, merged_headers, strategies = await self._ensure_client_session(
            request=request,
            session_ctx=session_ctx,
            policy=policy,
        )
        cfg, strategies = self._apply_client_config(
            session_ctx=session_ctx,
            client=client,
            cfg=cfg,
            strategies=strategies,
        )
        context = client["context"]
        context_headers = await self._apply_context_headers(context, merged_headers)
        warmup_performed, warmup_error = await self._maybe_run_warmup(
            request=request,
            policy=policy,
            cfg=cfg,
            client=client,
            context=context,
            session_ctx=session_ctx,
        )

        page = await context.new_page()
        challenge_trace = self._build_challenge_trace(page)
        execution_trace = CloakExecutionTrace(session_state="page_ready")
        try:
            network_idle_wait_attempted, network_idle_wait_timed_out = await self._navigate_page(
                page=page,
                request=request,
                policy=policy,
                cfg=cfg,
            )
            execution_trace.navigation_state = "completed"
            html, text, title, challenge_state = await self._resolve_challenge(
                page=page,
                context=context,
                request=request,
                policy=policy,
                cfg=cfg,
            )
            execution_trace.challenge_state = self._challenge_state_name(challenge_state)
            if challenge_state.challenge_detected and not challenge_state.challenge_resolved:
                cookies, storage_state, user_agent = await self._capture_context_state(context=context, page=page)
                self._sync_client_snapshot(
                    client=client,
                    session_ctx=session_ctx,
                    cookies=cookies,
                    storage_state=storage_state,
                    user_agent=user_agent,
                )
                return self._build_challenge_blocked_result(
                    page=page,
                    request=request,
                    client=client,
                    cfg=cfg,
                    strategies=strategies,
                    user_agent=user_agent,
                    context_headers=context_headers,
                    warmup_performed=warmup_performed,
                    warmup_error=warmup_error,
                    network_idle_wait_attempted=network_idle_wait_attempted,
                    network_idle_wait_timed_out=network_idle_wait_timed_out,
                    html=html,
                    text=text,
                    title=title,
                    execution_trace=execution_trace,
                    challenge_trace=challenge_trace,
                    challenge_state=challenge_state,
                )
            html, text, title, adult_gate_detected, adult_gate_passed, adult_gate_selector = await self._maybe_handle_adult_gate(
                page=page,
                request=request,
                policy=policy,
                html=html,
                text=text,
                title=title,
            )
            selector_found, selector_wait_error, selector_wait_attempted = await self._wait_for_selector_if_needed(
                page=page,
                request=request,
                policy=policy,
                challenge_state=challenge_state,
            )
            html, text, title = await self._settle_and_read_page(
                page=page,
                request=request,
                policy=policy,
                cfg=cfg,
            )
            cookies, storage_state, user_agent = await self._capture_context_state(context=context, page=page)
        except CloakBackendRunError:
            raise
        except NAVIGATION_FAILURE_EXCEPTIONS as exc:
            execution_trace.navigation_state = "failed"
            shot = artifact_path("screenshot", self.name, session_ctx.session_key)
            if shot and hasattr(page, "screenshot"):
                try:
                    await maybe_await(page.screenshot(path=shot))
                except SCREENSHOT_RECOVERABLE_EXCEPTIONS:
                    shot = None
            detail = f"; screenshot={shot}" if shot else ""
            raise CloakBackendRunError(
                f"CloakBrowser navigation failed{detail}",
                error_code="navigation_failed",
                metadata=self._build_failure_metadata(
                    error_code="navigation_failed",
                    failure_stage="navigation",
                    execution_trace=execution_trace,
                    failure_reason=type(exc).__name__,
                    screenshot=shot,
                    extra_metadata={"engine": "cloakbrowser"},
                ),
            ) from exc
        finally:
            if hasattr(page, "close"):
                await maybe_await(page.close())

        self._sync_client_snapshot(
            client=client,
            session_ctx=session_ctx,
            cookies=cookies,
            storage_state=storage_state,
            user_agent=user_agent,
        )

        return self._build_success_result(
            page=page,
            request=request,
            client=client,
            cfg=cfg,
            strategies=strategies,
            user_agent=user_agent,
            context_headers=context_headers,
            warmup_performed=warmup_performed,
            warmup_error=warmup_error,
            network_idle_wait_attempted=network_idle_wait_attempted,
            network_idle_wait_timed_out=network_idle_wait_timed_out,
            selector_found=selector_found,
            selector_wait_error=selector_wait_error,
            selector_wait_attempted=selector_wait_attempted,
            adult_gate_detected=adult_gate_detected,
            adult_gate_passed=adult_gate_passed,
            adult_gate_selector=adult_gate_selector,
            html=html,
            text=text,
            title=title,
            challenge_trace=challenge_trace,
            challenge_state=challenge_state,
        )

    async def preheat(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> bool:
        client = session_ctx.client if isinstance(session_ctx.client, dict) else None
        context = client.get("context") if isinstance(client, dict) else None
        if context is None:
            return False
        backend_config = self._build_backend_config(request=request, session_ctx=session_ctx, policy=policy)
        runtime_ctx = session_ctx.state.get("runtime_ctx")
        cfg = self._effective_config(
            session_key=session_ctx.session_key,
            backend_config=backend_config,
            runtime_ctx=runtime_ctx if isinstance(runtime_ctx, dict) else None,
        ).values
        return await self._preheat_context(
            context=context,
            request=request,
            policy=policy,
            cfg=cfg,
        )
