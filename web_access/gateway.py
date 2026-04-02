from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from datetime import datetime, timezone
from typing import Iterable
from urllib.parse import urlparse

from .cache import SnapshotCache
from .constants import HTTP_MODE, PAGE_STATE_CIRCUIT_OPEN, PAGE_STATE_SUCCESS, STEALTH_MODE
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
        self.session_manager = session_manager or SessionManager()
        self.detector = detector or Detector()
        self.executor_manager = executor_manager or ExecutorManager(base_ctx=self.base_ctx, detector=self.detector)
        self.cache = cache or SnapshotCache()
        self.health_tracker = health_tracker or ModeHealthTracker()
        self.metrics = metrics or GatewayMetrics()

    async def open(self, request: PageRequest) -> PageSnapshot:
        policy = self.policy_resolver.resolve_policy(request)
        normalized_request = self._apply_policy_defaults(request, policy)
        controls = resolve_web_access_controls(self.base_ctx)
        host = (urlparse(normalized_request.url).hostname or "").lower()
        cache_scope = policy.cache_scope

        if normalized_request.allow_cache:
            cached = self.cache.get(normalized_request, scope=cache_scope)
            if cached is not None:
                cached.metadata.setdefault("cache_hit", True)
                cached.metadata.setdefault("policy_name", policy.name)
                cached.metadata.setdefault("cache_scope", cache_scope)
                self.metrics.record(
                    source=normalized_request.source,
                    host=host,
                    policy_name=policy.name,
                    snapshot=cached,
                    cache_hit=True,
                )
                return cached

        requested_mode = normalized_request.force_mode or "auto"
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
                    snapshot = PageSnapshot(
                        ok=False,
                        url=normalized_request.url,
                        final_url=normalized_request.url,
                        mode=mode,
                        status=None,
                        html=None,
                        text=None,
                        title=None,
                        metadata={"transport_ok": False, "stealth_backend": backend_name},
                        errors=["circuit_open"],
                        page_state=PAGE_STATE_CIRCUIT_OPEN,
                    )
                    session_ctx = None
                    attempt_request = replace(
                        normalized_request,
                        force_mode=mode,
                        stealth_backend=backend_name if mode == STEALTH_MODE else normalized_request.stealth_backend,
                    )
                else:
                    session_key = normalized_request.session_key if policy.use_session else None
                    session_state: dict[str, object] = {
                        "runtime_ctx": dict(self.base_ctx),
                        "timeout_s": max(1, int(round(float(normalized_request.timeout_ms or policy.timeout_ms or 15000) / 1000.0))),
                        "preheat_enabled": bool(controls["preheat_enabled"]),
                        "preheat_interval_s": float(controls["preheat_interval_s"]),
                    }
                    session_metadata: dict[str, object] = {
                        "source": normalized_request.source,
                        "purpose": normalized_request.purpose,
                    }
                    if mode == STEALTH_MODE and backend_name:
                        profile = build_stealth_profile(
                            request=normalized_request,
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

                    session_ctx = self.session_manager.get(
                        session_key=session_key,
                        mode=mode,
                        backend_name=backend_name,
                        metadata=session_metadata,
                        state=session_state,
                        ttl_minutes=max(0, int(float(controls["session_ttl_s"]) / 60.0)),
                    )
                    runtime_ctx = session_ctx.state.get("runtime_ctx")
                    if isinstance(runtime_ctx, dict):
                        runtime_ctx.update(dict(self.base_ctx))
                    last_session_ctx = session_ctx
                    attempt_request = replace(
                        normalized_request,
                        force_mode=mode,
                        stealth_backend=backend_name if mode == STEALTH_MODE else normalized_request.stealth_backend,
                    )
                    try:
                        async with session_ctx.lock:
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
                            metadata={"transport_ok": False, "stealth_backend": backend_name},
                            errors=[str(exc)],
                        )
                    snapshot.page_state = self.detector.classify(snapshot, attempt_request)
                    snapshot.ok = snapshot.page_state == PAGE_STATE_SUCCESS
                    if snapshot.ok:
                        session_ctx.mark_success()
                    elif session_ctx.session_key and snapshot.page_state in {"login", "challenge", "cf_hard_challenge"}:
                        if not self._should_preserve_session(snapshot):
                            self.session_manager.invalidate(
                                session_ctx.session_key,
                                backend_name=session_ctx.backend_name,
                                mode=session_ctx.mode,
                            )
                    elif session_ctx.session_key and snapshot.page_state in {"executor_error", "transport_error", "timeout"}:
                        self.session_manager.invalidate(
                            session_ctx.session_key,
                            backend_name=session_ctx.backend_name,
                            mode=session_ctx.mode,
                        )

                elapsed_ms = round((time.perf_counter() - started_at) * 1000, 3)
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
                next_mode = self.detector.should_fallback(snapshot, normalized_request, policy)
                snapshot.metadata.setdefault("fallback_reason", self.detector.fallback_reason(snapshot.page_state))
                snapshots.append(snapshot)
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
                    url=normalized_request.url,
                    source=normalized_request.source,
                    mode=mode,
                    next_mode=next_mode,
                    status=snapshot.status,
                    page_state=snapshot.page_state,
                    ok=snapshot.ok,
                    elapsed_ms=elapsed_ms,
                )
                if self._should_try_next_backend(mode=mode, snapshot=snapshot, backend_index=backend_index, backend_chain=backend_chain):
                    continue

                is_final_attempt = attempt_index >= len(mode_chain)
                if next_mode is None or next_mode == mode or is_final_attempt:
                    snapshot.metadata.setdefault(
                        "challenge_seen_in_chain",
                        any(item.page_state in {"challenge", "cf_hard_challenge"} for item in snapshots),
                    )
                    snapshot.metadata.setdefault(
                        "failure_reasons_in_chain",
                        [item.page_state for item in snapshots if item.page_state not in {PAGE_STATE_SUCCESS}],
                    )
                    if snapshot.ok:
                        self._cache_if_needed(normalized_request, policy, snapshot)
                        if last_session_ctx is not None and mode == STEALTH_MODE:
                            self._schedule_session_preheat(
                                session_ctx=last_session_ctx,
                                request=attempt_request,
                                policy=policy,
                                mode=mode,
                            )
                    self.metrics.record(
                        source=normalized_request.source,
                        host=host,
                        policy_name=policy.name,
                        snapshot=snapshot,
                        fallback_depth=max(0, len(snapshots) - 1),
                        session_reused=bool(last_session_ctx.reused) if last_session_ctx is not None else False,
                        session_refresh=bool(last_session_ctx and last_session_ctx.last_transition in {"rotated", "refreshed"}),
                    )
                    return snapshot
                break

        final_snapshot = snapshots[-1]
        final_snapshot.metadata.setdefault(
            "challenge_seen_in_chain",
            any(item.page_state in {"challenge", "cf_hard_challenge"} for item in snapshots),
        )
        final_snapshot.metadata.setdefault(
            "failure_reasons_in_chain",
            [item.page_state for item in snapshots if item.page_state not in {PAGE_STATE_SUCCESS}],
        )
        self.metrics.record(
            source=normalized_request.source,
            host=host,
            policy_name=policy.name,
            snapshot=final_snapshot,
            fallback_depth=max(0, len(snapshots) - 1),
            session_reused=bool(last_session_ctx.reused) if last_session_ctx is not None else False,
            session_refresh=bool(last_session_ctx and last_session_ctx.last_transition in {"rotated", "refreshed"}),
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

    async def shutdown(self) -> None:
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
        return snapshot.page_state not in {PAGE_STATE_SUCCESS, "login", "consent", "cf_hard_challenge", PAGE_STATE_CIRCUIT_OPEN}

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
        return bool(metadata.get("challenge_clearance_seen"))
