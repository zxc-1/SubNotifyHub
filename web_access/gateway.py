from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from datetime import datetime, timezone
from typing import Iterable
from urllib.parse import urlparse

from .cache import SnapshotCache
from .constants import (
    HTTP_MODE,
    PAGE_STATE_CF_HARD_CHALLENGE,
    PAGE_STATE_CIRCUIT_OPEN,
    PAGE_STATE_CONSENT,
    PAGE_STATE_DISABLED,
    PAGE_STATE_LOGIN,
    PAGE_STATE_SUCCESS,
    STEALTH_MODE,
)
from .detectors import Detector
from .executors.manager import ExecutorManager
from .health import ModeHealthTracker
from .logging import log_event
from .metrics import GatewayMetrics
from .models import AccessPolicy, PageRequest, PageSnapshot
from .policies import PolicyResolver
from .runtime_profile import build_stealth_profile, resolve_web_access_controls
from .sessions import SessionContext, SessionManager


class PageGateway:
    def __init__(
        self,
        base_ctx: dict | None = None,
        *,
        policy_resolver: PolicyResolver | None = None,
        session_manager: SessionManager | None = None,
        executor_manager: ExecutorManager | None = None,
        detector: Detector | None = None,
        cache: SnapshotCache | None = None,
        health_tracker: ModeHealthTracker | None = None,
        metrics: GatewayMetrics | None = None,
    ) -> None:
        self.base_ctx = base_ctx or {}
        self.policy_resolver = policy_resolver or PolicyResolver()
        self._owns_session_manager = session_manager is None
        self.session_manager = session_manager or SessionManager()
        self.detector = detector or Detector()
        self.executor_manager = executor_manager or ExecutorManager(base_ctx=self.base_ctx, detector=self.detector)
        self.cache = cache or SnapshotCache()
        self.health_tracker = health_tracker or ModeHealthTracker()
        self.metrics = metrics or GatewayMetrics()

    def _record_cache_hit(self, *, policy: AccessPolicy, host: str, request: PageRequest, snapshot: PageSnapshot, cache_scope: str) -> PageSnapshot:
        snapshot.metadata.setdefault("cache_hit", True)
        snapshot.metadata.setdefault("policy_name", policy.name)
        snapshot.metadata.setdefault("cache_scope", cache_scope)
        self.metrics.record(
            source=request.source,
            host=host,
            policy_name=policy.name,
            snapshot=snapshot,
            cache_hit=True,
        )
        return snapshot

    def _circuit_open_snapshot(self, *, request: PageRequest, mode: str, backend_name: str | None) -> PageSnapshot:
        metadata = {"transport_ok": False, "stealth_backend": backend_name}
        self._inherit_latest_session_diagnostics(metadata, session_key=request.session_key)
        return PageSnapshot(
            ok=False,
            url=request.url,
            final_url=request.url,
            mode=mode,
            status=None,
            html=None,
            text=None,
            title=None,
            metadata=metadata,
            errors=["circuit_open"],
            page_state=PAGE_STATE_CIRCUIT_OPEN,
        )

    def _disabled_snapshot(self, *, request: PageRequest, policy: AccessPolicy, requested_mode: str) -> PageSnapshot:
        return PageSnapshot(
            ok=False,
            url=request.url,
            final_url=request.url,
            mode=request.force_mode or policy.primary_mode,
            status=None,
            html=None,
            text=None,
            title=None,
            metadata={
                "transport_ok": False,
                "policy_name": policy.name,
                "requested_mode": requested_mode,
                "web_access_enabled": False,
                "timing_total_ms": 0.0,
            },
            errors=["web_access_disabled"],
            page_state=PAGE_STATE_DISABLED,
        )

    def _inherit_latest_session_diagnostics(self, metadata: dict[str, object], *, session_key: str | None) -> None:
        if not session_key:
            return
        bundle = self.session_manager.export_state_bundle(session_key)
        diagnostics = dict((bundle or {}).get("diagnostics") or {})
        for key in ("challenge_kind", "solver_name", "solver_ok", "solver_failure_reason", "solver_replay_count"):
            value = diagnostics.get(key)
            if value is not None:
                metadata.setdefault(key, value)

    def _build_attempt_request(self, request: PageRequest, *, mode: str, backend_name: str | None) -> PageRequest:
        return replace(
            request,
            force_mode=mode,
            stealth_backend=backend_name if mode == STEALTH_MODE else request.stealth_backend,
        )

    def _session_state(
        self,
        *,
        request: PageRequest,
        policy: AccessPolicy,
        controls: dict[str, object],
        mode: str,
        backend_name: str | None,
    ) -> tuple[dict[str, object], dict[str, object]]:
        session_state: dict[str, object] = {
            "runtime_ctx": dict(self.base_ctx),
            "timeout_s": max(1, int(round(float(request.timeout_ms or policy.timeout_ms or 15000) / 1000.0))),
            "preheat_enabled": bool(controls["preheat_enabled"]),
            "preheat_interval_s": float(controls["preheat_interval_s"]),
        }
        session_metadata: dict[str, object] = {
            "source": request.source,
            "purpose": request.purpose,
        }
        if mode == STEALTH_MODE and backend_name:
            profile = build_stealth_profile(
                request=request,
                policy=policy,
                base_ctx=self.base_ctx,
                backend_name=backend_name,
            )
            session_state.update(
                {
                    "profile_fingerprint": profile["profile_fingerprint"],
                    "profile_dir": profile["profile_dir"],
                    "locale": profile["locale"],
                    "timezone": profile["timezone_id"],
                    "proxy": profile["proxy"],
                    "user_agent": profile["user_agent"],
                    "viewport": profile["viewport_key"],
                    "stealth_backend": profile["stealth_backend"],
                    "browser_type": profile["browser_type"],
                    "stealth_profile": dict(profile["config_overrides"]),
                }
            )
            session_metadata["proxy"] = profile["proxy"]
        return session_state, session_metadata

    async def _open_with_session(
        self,
        *,
        request: PageRequest,
        policy: AccessPolicy,
        controls: dict[str, object],
        mode: str,
        backend_name: str | None,
    ) -> tuple[PageSnapshot, SessionContext | None, PageRequest]:
        session_key = request.session_key if policy.use_session else None
        while True:
            if session_key:
                await self.session_manager.wait_for_release(session_key, mode, backend_name=backend_name)
            session_state, session_metadata = self._session_state(
                request=request,
                policy=policy,
                controls=controls,
                mode=mode,
                backend_name=backend_name,
            )
            session_ctx = await self.session_manager.get_async(
                session_key=session_key,
                mode=mode,
                backend_name=backend_name,
                metadata=session_metadata,
                state=session_state,
                ttl_seconds=float(controls["session_ttl_s"]),
            )
            if session_key and session_ctx.last_transition == "rotated":
                await self.session_manager.wait_for_release(session_key, mode, backend_name=backend_name)
            runtime_ctx = session_ctx.state.get("runtime_ctx")
            if isinstance(runtime_ctx, dict):
                runtime_ctx.update(dict(self.base_ctx))
            attempt_request = self._build_attempt_request(request, mode=mode, backend_name=backend_name)
            try:
                async with session_ctx.lock:
                    if session_key and not self.session_manager.owns(session_ctx):
                        continue
                    snapshot = await self.executor_manager.run(
                        mode=mode,
                        request=attempt_request,
                        session_ctx=session_ctx,
                        policy=policy,
                    )
            except Exception as exc:
                snapshot = PageSnapshot(
                    ok=False,
                    url=attempt_request.url,
                    final_url=attempt_request.url,
                    mode=mode,
                    status=None,
                    html=None,
                    text=None,
                    title=None,
                    metadata={
                        "transport_ok": False,
                        "stealth_backend": backend_name,
                        **dict(getattr(exc, "metadata", None) or {}),
                    },
                    errors=[str(exc)],
                )
                error_code = getattr(exc, "error_code", None)
                if error_code:
                    snapshot.metadata.setdefault("error_code", error_code)
            return snapshot, session_ctx, attempt_request

    async def _handle_session_result(self, *, snapshot: PageSnapshot, session_ctx: SessionContext | None) -> None:
        if session_ctx is None:
            return
        challenge_kind = str(snapshot.metadata.get("challenge_kind") or "").strip() or None
        self.session_manager.record_page_attempt(
            session_ctx,
            final_url=snapshot.final_url or snapshot.url,
            status=snapshot.status,
            challenge_kind=challenge_kind,
            attempt_mode=snapshot.mode,
        )
        solver_metadata = {
            key: snapshot.metadata.get(key) for key in ("solver_name", "solver_ok", "solver_failure_reason", "solver_replay_count") if key in snapshot.metadata
        }
        if solver_metadata:
            session_ctx.state.update(solver_metadata)
        if snapshot.ok:
            session_ctx.mark_success()
            await self.session_manager.record_page_success_async(session_ctx)
            return
        if session_ctx.mode != HTTP_MODE and session_ctx.session_key and snapshot.page_state in {"login", "challenge", "cf_hard_challenge"}:
            if not self._should_preserve_session(snapshot):
                self.session_manager.invalidate(
                    session_ctx.session_key,
                    backend_name=session_ctx.backend_name,
                    mode=session_ctx.mode,
                )
            return
        if session_ctx.mode != HTTP_MODE and session_ctx.session_key and snapshot.page_state in {"executor_error", "transport_error", "timeout"}:
            self.session_manager.invalidate(
                session_ctx.session_key,
                backend_name=session_ctx.backend_name,
                mode=session_ctx.mode,
            )

    def _annotate_snapshot(
        self,
        *,
        snapshot: PageSnapshot,
        policy: AccessPolicy,
        requested_mode: str,
        attempt_index: int,
        backend_index: int,
        backend_chain: tuple[str | None, ...],
        backend_name: str | None,
        elapsed_ms: float,
        last_session_ctx: SessionContext | None,
    ) -> None:
        snapshot.metadata.setdefault("timing_total_ms", elapsed_ms)
        snapshot.metadata.setdefault("policy_name", policy.name)
        snapshot.metadata.setdefault("requested_mode", requested_mode)
        snapshot.metadata.setdefault("attempt_index", attempt_index)
        snapshot.metadata.setdefault("backend_attempt_index", backend_index)
        snapshot.metadata.setdefault("stealth_backend", backend_name)
        snapshot.metadata.setdefault("stealth_backend_chain", list(backend_chain))
        if last_session_ctx is not None:
            snapshot.metadata.setdefault("session_transition", last_session_ctx.last_transition)
            snapshot.metadata.setdefault("profile_fingerprint", last_session_ctx.state.get("profile_fingerprint"))

    def _record_attempt_result(
        self,
        *,
        snapshot: PageSnapshot,
        request: PageRequest,
        host: str,
        mode: str,
        backend_name: str | None,
        next_mode: str | None,
        elapsed_ms: float,
        policy: AccessPolicy,
    ) -> None:
        if snapshot.page_state != PAGE_STATE_CIRCUIT_OPEN:
            if snapshot.ok or snapshot.page_state not in {PAGE_STATE_LOGIN, PAGE_STATE_CONSENT}:
                self.health_tracker.record_result(
                    host=host,
                    mode=mode,
                    backend_name=backend_name,
                    ok=snapshot.ok,
                    threshold=policy.circuit_breaker_threshold,
                    cooldown_sec=policy.circuit_breaker_cooldown_sec,
                    failure_reason=snapshot.page_state,
                )
        log_event(
            "web_access.attempt",
            url=request.url,
            source=request.source,
            mode=mode,
            next_mode=next_mode,
            status=snapshot.status,
            page_state=snapshot.page_state,
            ok=snapshot.ok,
            elapsed_ms=elapsed_ms,
        )

    def _finalize_snapshot_chain(self, *, snapshot: PageSnapshot, snapshots: list[PageSnapshot]) -> None:
        if snapshot.mode == STEALTH_MODE and snapshots:
            prior_http = next((item for item in snapshots if item.mode == HTTP_MODE), None)
            if prior_http is not None:
                prior_chain = list(prior_http.metadata.get("page_transport_chain") or ["http"])
                if "http_replay" not in prior_chain and int(prior_http.metadata.get("http_retry_count") or 0) > 0:
                    prior_chain.append("http_replay")
                snapshot.metadata.setdefault("http_retry_count", int(prior_http.metadata.get("http_retry_count") or 0))
                snapshot.metadata.setdefault("page_transport_chain", [*prior_chain, "stealth"])
                snapshot.metadata.setdefault("stealth_attempt_count", 1)
        elif snapshot.mode == HTTP_MODE:
            snapshot.metadata.setdefault("page_transport_chain", ["http"])
            snapshot.metadata.setdefault("http_retry_count", 0)
            snapshot.metadata.setdefault("stealth_attempt_count", 0)
        snapshot.metadata.setdefault(
            "challenge_seen_in_chain",
            any(item.page_state in {"challenge", "cf_hard_challenge"} for item in snapshots),
        )
        snapshot.metadata.setdefault(
            "failure_reasons_in_chain",
            [item.page_state for item in snapshots if item.page_state not in {PAGE_STATE_SUCCESS}],
        )

    def _record_metrics(
        self,
        *,
        request: PageRequest,
        host: str,
        policy: AccessPolicy,
        snapshot: PageSnapshot,
        snapshots: list[PageSnapshot],
        last_session_ctx: SessionContext | None,
    ) -> None:
        self.metrics.record(
            source=request.source,
            host=host,
            policy_name=policy.name,
            snapshot=snapshot,
            fallback_depth=max(0, len(snapshots) - 1),
            session_reused=bool(last_session_ctx.reused) if last_session_ctx is not None else False,
            session_refresh=bool(last_session_ctx and last_session_ctx.last_transition in {"rotated", "refreshed"}),
        )

    async def open(self, request: PageRequest) -> PageSnapshot:
        policy = self.policy_resolver.resolve_policy(request)
        normalized_request = self._apply_policy_defaults(request, policy)
        controls = resolve_web_access_controls(self.base_ctx)
        host = (urlparse(normalized_request.url).hostname or "").lower()
        cache_scope = policy.cache_scope
        requested_mode = normalized_request.force_mode or "auto"

        if not bool(controls["enabled"]):
            snapshot = self._disabled_snapshot(request=normalized_request, policy=policy, requested_mode=requested_mode)
            self.metrics.record(
                source=normalized_request.source,
                host=host,
                policy_name=policy.name,
                snapshot=snapshot,
            )
            return snapshot

        if normalized_request.allow_cache:
            cached = self.cache.get(normalized_request, scope=cache_scope)
            if cached is not None:
                return self._record_cache_hit(
                    policy=policy,
                    host=host,
                    request=normalized_request,
                    snapshot=cached,
                    cache_scope=cache_scope,
                )

        snapshots: list[PageSnapshot] = []
        last_session_ctx: SessionContext | None = None
        max_attempts = max(1, int(controls["max_attempts"]))
        mode_chain = list(self._build_mode_chain(normalized_request, policy))[:max_attempts]
        if not mode_chain:
            mode_chain = [policy.primary_mode]

        for attempt_index, mode in enumerate(mode_chain, start=1):
            backend_chain = self._resolve_backend_chain(normalized_request, policy, mode)
            for backend_index, backend_name in enumerate(backend_chain, start=1):
                started_at = time.perf_counter()
                if self.health_tracker.should_skip(host, mode, backend_name):
                    snapshot = self._circuit_open_snapshot(request=normalized_request, mode=mode, backend_name=backend_name)
                    session_ctx = None
                    attempt_request = self._build_attempt_request(normalized_request, mode=mode, backend_name=backend_name)
                else:
                    snapshot, session_ctx, attempt_request = await self._open_with_session(
                        request=normalized_request,
                        policy=policy,
                        controls=controls,
                        mode=mode,
                        backend_name=backend_name,
                    )
                    last_session_ctx = session_ctx
                    preserve_executor_page_state = bool(
                        mode == HTTP_MODE
                        and str(normalized_request.source or "").strip().lower() == "sehuatang"
                        and (
                            snapshot.metadata.get("challenge_kind") == "sehuatang_safe_gate"
                            or int(snapshot.metadata.get("http_retry_count") or 0) > 0
                            or bool(snapshot.metadata.get("safe_gate_resolved"))
                        )
                    )
                    if not preserve_executor_page_state:
                        snapshot.page_state = self.detector.classify(snapshot, attempt_request)
                    snapshot.ok = snapshot.page_state == PAGE_STATE_SUCCESS
                    await self._handle_session_result(snapshot=snapshot, session_ctx=session_ctx)

                elapsed_ms = round((time.perf_counter() - started_at) * 1000, 3)
                self._annotate_snapshot(
                    snapshot=snapshot,
                    policy=policy,
                    requested_mode=requested_mode,
                    attempt_index=attempt_index,
                    backend_index=backend_index,
                    backend_chain=backend_chain,
                    backend_name=backend_name,
                    elapsed_ms=elapsed_ms,
                    last_session_ctx=last_session_ctx,
                )
                next_mode = self.detector.should_fallback(snapshot, normalized_request, policy)
                snapshot.metadata.setdefault("fallback_reason", self.detector.fallback_reason(snapshot.page_state))
                snapshots.append(snapshot)
                self._record_attempt_result(
                    snapshot=snapshot,
                    request=normalized_request,
                    host=host,
                    mode=mode,
                    backend_name=backend_name,
                    next_mode=next_mode,
                    elapsed_ms=elapsed_ms,
                    policy=policy,
                )
                if self._should_try_next_backend(mode=mode, snapshot=snapshot, backend_index=backend_index, backend_chain=backend_chain):
                    continue

                is_final_attempt = attempt_index >= len(mode_chain)
                if next_mode is None or next_mode == mode or is_final_attempt:
                    self._finalize_snapshot_chain(snapshot=snapshot, snapshots=snapshots)
                    self._cache_if_needed(normalized_request, policy, snapshot)
                    if snapshot.ok:
                        if last_session_ctx is not None and mode == STEALTH_MODE:
                            self._schedule_session_preheat(
                                session_ctx=last_session_ctx,
                                request=attempt_request,
                                policy=policy,
                                mode=mode,
                            )
                    self._record_metrics(
                        request=normalized_request,
                        host=host,
                        policy=policy,
                        snapshot=snapshot,
                        snapshots=snapshots,
                        last_session_ctx=last_session_ctx,
                    )
                    return snapshot
                break

        final_snapshot = snapshots[-1]
        self._finalize_snapshot_chain(snapshot=final_snapshot, snapshots=snapshots)
        self._cache_if_needed(normalized_request, policy, final_snapshot)
        self._record_metrics(
            request=normalized_request,
            host=host,
            policy=policy,
            snapshot=final_snapshot,
            snapshots=snapshots,
            last_session_ctx=last_session_ctx,
        )
        return final_snapshot

    async def open_url(
        self,
        url: str,
        *,
        source: str,
        purpose: str,
        referer: str | None = None,
        session_key: str | None = None,
        wait_selector: str | None = None,
        force_mode: str | None = None,
        stealth_backend: str | None = None,
    ) -> PageSnapshot:
        return await self.open(
            PageRequest(
                source=source,
                url=url,
                purpose=purpose,
                referer=referer,
                session_key=session_key,
                wait_selector=wait_selector,
                force_mode=force_mode,
                stealth_backend=stealth_backend,
            )
        )

    def list_sessions(self) -> list[dict[str, object]]:
        return self.session_manager.list_sessions()

    def destroy_session(self, session_key: str, backend_name: str | None = None) -> None:
        self.session_manager.destroy(session_key, backend_name=backend_name)

    def export_cookie_bundle(self, session_key: str, backend_name: str | None = None) -> dict[str, object] | None:
        return self.session_manager.export_cookie_bundle(session_key, backend_name=backend_name)

    def export_state_bundle(self, session_key: str, backend_name: str | None = None) -> dict[str, object] | None:
        return self.session_manager.export_state_bundle(session_key, backend_name=backend_name)

    def get_session_client(self, session_key: str, backend_name: str | None = None):
        return self.session_manager.get_session_client(session_key, backend_name=backend_name)

    def list_health(self) -> list[dict[str, object]]:
        return self.health_tracker.snapshot()

    def list_metrics(self) -> dict[str, object]:
        return self.metrics.summary()

    def list_domain_governance(self) -> list[dict[str, object]]:
        return self.policy_resolver.list_domain_rules()

    async def shutdown(self, *, clear_sessions: bool = False) -> None:
        if self._owns_session_manager or clear_sessions:
            await self.session_manager.close_all()

    def _resolve_backend_chain(self, request: PageRequest, policy: AccessPolicy, mode: str) -> tuple[str | None, ...]:
        if mode != STEALTH_MODE:
            return (None,)
        resolver = self.policy_resolver
        if hasattr(resolver, "resolve_stealth_backends"):
            backends = tuple(resolver.resolve_stealth_backends(request, policy) or ())
            if backends:
                return backends
        return (self.policy_resolver.resolve_stealth_backend(request, policy),)

    @staticmethod
    def _should_try_next_backend(*, mode: str, snapshot: PageSnapshot, backend_index: int, backend_chain: tuple[str | None, ...]) -> bool:
        if mode != STEALTH_MODE or backend_index >= len(backend_chain):
            return False
        return snapshot.page_state not in {PAGE_STATE_SUCCESS, "login", "consent"}

    def _apply_policy_defaults(self, request: PageRequest, policy: AccessPolicy) -> PageRequest:
        runtime_hints = self.policy_resolver.resolve_runtime_hints(request, policy)
        wait_selector = request.wait_selector or policy.default_wait_selector
        require_visible_text = request.require_visible_text or policy.default_require_visible_text
        session_key = request.session_key
        if policy.session_required and not session_key:
            host = (urlparse(request.url).hostname or "site").lower()
            session_key = f"auto:{policy.name}:{host}"
        return replace(
            request,
            session_key=session_key,
            timeout_ms=request.timeout_ms or policy.timeout_ms,
            wait_selector=wait_selector,
            require_visible_text=require_visible_text,
            runtime_hints=runtime_hints,
        )

    @staticmethod
    def _build_mode_chain(request: PageRequest, policy: AccessPolicy) -> Iterable[str]:
        if request.force_mode:
            yield request.force_mode
            return
        chain: list[str] = [policy.primary_mode]
        if policy.primary_mode == HTTP_MODE and policy.allow_stealth_fallback:
            chain.append(STEALTH_MODE)
        seen: set[str] = set()
        for mode in chain:
            if mode not in seen:
                seen.add(mode)
                yield mode

    def _cache_if_needed(self, request: PageRequest, policy: AccessPolicy, snapshot: PageSnapshot) -> None:
        if not request.allow_cache:
            return
        if snapshot.page_state in {PAGE_STATE_CIRCUIT_OPEN, PAGE_STATE_DISABLED}:
            return
        ttl_sec = self.policy_resolver.resolve_cache_ttl(policy, snapshot_state=snapshot.page_state)
        if ttl_sec <= 0:
            return
        self.cache.set(request, snapshot, ttl_sec=ttl_sec, scope=policy.cache_scope)

    def _schedule_session_preheat(
        self,
        *,
        session_ctx: SessionContext,
        request: PageRequest,
        policy: AccessPolicy,
        mode: str,
    ) -> None:
        if session_ctx.client is None:
            return
        if not bool(session_ctx.state.get("preheat_enabled")):
            return
        interval_s = max(0.0, float(session_ctx.state.get("preheat_interval_s") or 0.0))
        now = datetime.now(timezone.utc)
        if session_ctx.last_preheat_at is not None and (now - session_ctx.last_preheat_at).total_seconds() < interval_s:
            return
        if session_ctx.preheat_task is not None and not session_ctx.preheat_task.done():
            return

        session_ctx.last_preheat_at = now
        session_ctx.last_preheat_status = "scheduled"

        async def _runner() -> None:
            try:
                async with session_ctx.lock:
                    warmed = await self.executor_manager.preheat(
                        mode=mode,
                        request=request,
                        session_ctx=session_ctx,
                        policy=policy,
                    )
                session_ctx.last_preheat_status = "done" if warmed else "skipped"
            except asyncio.CancelledError:
                session_ctx.last_preheat_status = "cancelled"
                raise
            except Exception as exc:
                session_ctx.last_preheat_status = f"error:{type(exc).__name__}"

        try:
            session_ctx.preheat_task = asyncio.create_task(_runner(), name=f"web_access_preheat:{session_ctx.session_key or 'anon'}")
        except TypeError:
            session_ctx.preheat_task = asyncio.create_task(_runner())

    @staticmethod
    def _should_preserve_session(snapshot: PageSnapshot) -> bool:
        metadata = dict(snapshot.metadata or {})
        if snapshot.page_state == PAGE_STATE_CF_HARD_CHALLENGE:
            return False
        return bool(metadata.get("challenge_clearance_seen"))
