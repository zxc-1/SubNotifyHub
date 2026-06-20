from __future__ import annotations

import asyncio
import copy
import inspect
import weakref
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from core.suppress import suppress

from .constants import DEFAULT_SESSION_TTL_MINUTES

SessionFactory = Callable[[], tuple[Any, Callable[[], Any] | None]]


@dataclass(slots=True)
class SessionContext:
    session_key: str | None
    mode: str
    client: Any = None
    backend_name: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_success_at: datetime | None = None
    expires_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)
    reused: bool = False
    last_transition: str = "created"
    rotation_reason: str | None = None
    last_preheat_at: datetime | None = None
    last_preheat_status: str | None = None
    preheat_task: asyncio.Task[Any] | None = None
    runtime_refresh_task: asyncio.Future[Any] | None = None
    _close: Callable[[], Any] | None = None
    _locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = field(default_factory=weakref.WeakKeyDictionary, init=False, repr=False)

    @property
    def lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        lk = self._locks.get(loop)
        if lk is None:
            lk = asyncio.Lock()
            self._locks[loop] = lk
        return lk

    def mark_success(self) -> None:
        self.last_success_at = datetime.now(timezone.utc)

    def is_expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= datetime.now(timezone.utc)

    def age_seconds(self) -> float:
        return max((datetime.now(timezone.utc) - self.created_at).total_seconds(), 0.0)

    def close(self) -> Any | None:
        if self.preheat_task is not None and not self.preheat_task.done():
            self.preheat_task.cancel()
        if self.runtime_refresh_task is not None and not self.runtime_refresh_task.done():
            self.runtime_refresh_task.cancel()
        if self._close is None:
            return None
        return self._close()


class SessionManager:
    def __init__(self, default_ttl_minutes: int = DEFAULT_SESSION_TTL_MINUTES) -> None:
        self._sessions: dict[tuple[str, str, str | None], SessionContext] = {}
        self._pending_closes: dict[tuple[str, str, str | None], asyncio.Task[Any]] = {}
        self.default_ttl_minutes = int(default_ttl_minutes)

    @staticmethod
    def _cache_key(session_key: str, mode: str, backend_name: str | None = None) -> tuple[str, str, str | None]:
        return (session_key, mode, backend_name if mode == "stealth" else None)

    def get(
        self,
        session_key: str | None,
        mode: str,
        factory: SessionFactory | None = None,
        backend_name: str | None = None,
        metadata: dict[str, Any] | None = None,
        state: dict[str, Any] | None = None,
        ttl_minutes: int | None = None,
        ttl_seconds: float | None = None,
    ) -> SessionContext:
        metadata = dict(metadata or {})
        state = self._normalize_state(state or metadata)
        expires_at = self._expires_at(ttl_minutes=ttl_minutes, ttl_seconds=ttl_seconds)

        if not session_key:
            if factory is not None:
                client, close_fn = factory()
                return SessionContext(
                    session_key=None,
                    mode=mode,
                    client=client,
                    backend_name=backend_name,
                    metadata=metadata,
                    state=state,
                    expires_at=expires_at,
                    reused=False,
                    _close=close_fn,
                )
            return SessionContext(
                session_key=None,
                mode=mode,
                client=None,
                backend_name=backend_name,
                metadata=metadata,
                state=state,
                expires_at=expires_at,
                reused=False,
            )

        cache_key = self._cache_key(session_key, mode, backend_name)
        current = self._sessions.get(cache_key)
        rotation_reason: str | None = None
        if current is not None:
            if current.is_expired():
                rotation_reason = "expired"
                self._close_context_sync(current, cache_key=cache_key)
                self._sessions.pop(cache_key, None)
            else:
                metadata_mismatch = self._metadata_mismatch(current.metadata, metadata)
                state_mismatch = self._state_mismatch(current.state, state)
                if metadata_mismatch or state_mismatch:
                    rotation_reason = metadata_mismatch or state_mismatch
                    self._close_context_sync(current, cache_key=cache_key)
                    self._sessions.pop(cache_key, None)
                else:
                    self._apply_runtime_refresh(current, state)
                    current.metadata.update(metadata)
                    for key, value in state.items():
                        if key == "stealth_profile" and isinstance(value, dict):
                            current.state[key] = dict(value)
                        else:
                            current.state[key] = value
                    current.reused = True
                    return current

        if factory is None:
            context = SessionContext(
                session_key=session_key,
                mode=mode,
                client=None,
                backend_name=backend_name,
                metadata=metadata,
                state=state,
                expires_at=expires_at,
                reused=False,
                last_transition="rotated" if rotation_reason else "created",
                rotation_reason=rotation_reason,
            )
        else:
            client, close_fn = factory()
            context = SessionContext(
                session_key=session_key,
                mode=mode,
                client=client,
                backend_name=backend_name,
                metadata=metadata,
                state=state,
                expires_at=expires_at,
                reused=False,
                last_transition="rotated" if rotation_reason else "created",
                rotation_reason=rotation_reason,
                _close=close_fn,
            )
        self._sessions[cache_key] = context
        return context

    async def get_async(
        self,
        session_key: str | None,
        mode: str,
        factory: SessionFactory | None = None,
        backend_name: str | None = None,
        metadata: dict[str, Any] | None = None,
        state: dict[str, Any] | None = None,
        ttl_minutes: int | None = None,
        ttl_seconds: float | None = None,
    ) -> SessionContext:
        context = self.get(
            session_key=session_key,
            mode=mode,
            factory=factory,
            backend_name=backend_name,
            metadata=metadata,
            state=state,
            ttl_minutes=ttl_minutes,
            ttl_seconds=ttl_seconds,
        )
        await self._await_runtime_refresh(context)
        return context

    def _expires_at(self, *, ttl_minutes: int | None, ttl_seconds: float | None) -> datetime | None:
        if ttl_seconds is not None:
            ttl_value = float(ttl_seconds)
            return None if ttl_value <= 0 else datetime.now(timezone.utc) + timedelta(seconds=ttl_value)
        ttl_value = self.default_ttl_minutes if ttl_minutes is None else int(ttl_minutes)
        return None if ttl_value <= 0 else datetime.now(timezone.utc) + timedelta(minutes=ttl_value)

    @staticmethod
    def _normalize_state(raw: dict[str, Any]) -> dict[str, Any]:
        keep = {
            "proxy",
            "locale",
            "timezone",
            "user_agent",
            "profile_dir",
            "storage_state",
            "runtime_ctx",
            "profile_fingerprint",
            "viewport",
            "stealth_backend",
            "browser_type",
            "timeout_s",
            "preheat_enabled",
            "preheat_interval_s",
            "stealth_profile",
            "cookie_jar",
            "site_state",
            "safeid",
            "last_final_url",
            "last_status",
            "challenge_kind",
            "solver_trace",
            "solver_name",
            "solver_ok",
            "solver_failure_reason",
            "solver_replay_count",
            "page_referer",
            "last_attempt_mode",
        }
        return {key: value for key, value in dict(raw).items() if key in keep and value is not None}

    @staticmethod
    def _metadata_mismatch(current: dict[str, Any], desired: dict[str, Any]) -> str | None:
        sticky_keys = {"proxy"}
        for key in sticky_keys:
            if key in desired and current.get(key) != desired.get(key):
                return key
        return None

    @staticmethod
    def _state_mismatch(current: dict[str, Any], desired: dict[str, Any]) -> str | None:
        sticky_keys = (
            "profile_fingerprint",
            "proxy",
            "locale",
            "timezone",
            "user_agent",
            "profile_dir",
            "viewport",
            "stealth_backend",
            "browser_type",
            "stealth_profile",
        )
        for key in sticky_keys:
            if key in desired and current.get(key) != desired.get(key):
                return key
        return None

    def _apply_runtime_refresh(self, current: SessionContext, desired: dict[str, Any]) -> bool:
        changed = False
        timeout_s = desired.get("timeout_s")
        if timeout_s is not None and current.state.get("timeout_s") != timeout_s:
            previous_timeout = current.state.get("timeout_s")
            previous_timeout_exists = "timeout_s" in current.state
            refresh_failed = False
            client = current.client
            if client is not None and hasattr(client, "refresh_runtime_config"):
                try:
                    result = client.refresh_runtime_config(timeout_s=int(timeout_s))
                except TypeError:
                    result = client.refresh_runtime_config(int(timeout_s))
                except Exception as exc:
                    suppress(site="web_access/sessions:runtime_refresh", exc=exc, fallback=None)
                    refresh_failed = True
                    result = None
                if inspect.isawaitable(result):
                    try:
                        asyncio.get_running_loop()
                    except RuntimeError:
                        try:
                            asyncio.run(self._await_runtime_refresh_result(result))
                        except Exception as exc:
                            suppress(site="web_access/sessions:runtime_refresh", exc=exc, fallback=None)
                            refresh_failed = True
                    else:
                        task = asyncio.ensure_future(result)
                        task._web_access_previous_timeout_s = previous_timeout
                        task._web_access_previous_timeout_exists = previous_timeout_exists
                        task._web_access_desired_timeout_s = int(timeout_s)
                        current.runtime_refresh_task = task

                        def _cleanup(done_task: asyncio.Future[Any], *, owner: SessionContext = current) -> None:
                            try:
                                self._observe_runtime_refresh_task(done_task, owner=owner)
                            finally:
                                if owner.runtime_refresh_task is done_task:
                                    owner.runtime_refresh_task = None

                        task.add_done_callback(_cleanup)
            if refresh_failed:
                if previous_timeout_exists:
                    desired["timeout_s"] = previous_timeout
                else:
                    desired.pop("timeout_s", None)
            else:
                current.state["timeout_s"] = int(timeout_s)
                changed = True
        for key in ("preheat_enabled", "preheat_interval_s"):
            if key in desired and current.state.get(key) != desired.get(key):
                current.state[key] = desired.get(key)
                changed = True
        current.last_transition = "refreshed" if changed else "reused"
        current.rotation_reason = None
        current.reused = True
        return changed

    @staticmethod
    async def _await_runtime_refresh_result(result: Any) -> None:
        await result

    @staticmethod
    def _rollback_runtime_refresh_failure(task: asyncio.Future[Any], owner: SessionContext) -> None:
        desired_timeout = getattr(task, "_web_access_desired_timeout_s", None)
        if desired_timeout is not None and owner.state.get("timeout_s") == desired_timeout:
            if bool(getattr(task, "_web_access_previous_timeout_exists", False)):
                owner.state["timeout_s"] = getattr(task, "_web_access_previous_timeout_s", None)
            else:
                owner.state.pop("timeout_s", None)
        if owner.last_transition == "refreshed":
            owner.last_transition = "reused"
            owner.rotation_reason = None

    @staticmethod
    def _observe_runtime_refresh_task(task: asyncio.Future[Any], *, owner: SessionContext | None = None) -> None:
        if bool(getattr(task, "_web_access_runtime_refresh_observed", False)):
            return
        task._web_access_runtime_refresh_observed = True
        try:
            task.result()
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if owner is not None:
                SessionManager._rollback_runtime_refresh_failure(task, owner)
            suppress(site="web_access/sessions:runtime_refresh_task", exc=exc, fallback=None)

    async def _await_runtime_refresh(self, ctx: SessionContext) -> None:
        task = ctx.runtime_refresh_task
        if task is None:
            return
        try:
            await asyncio.shield(task)
        except Exception:
            self._observe_runtime_refresh_task(task, owner=ctx)
        finally:
            if ctx.runtime_refresh_task is task:
                ctx.runtime_refresh_task = None

    def destroy(self, session_key: str, backend_name: str | None = None, mode: str | None = None) -> None:
        doomed = [
            key
            for key in self._sessions
            if key[0] == session_key and (mode is None or key[1] == mode) and (backend_name is None or key[2] == backend_name or key[1] != "stealth")
        ]
        for key in doomed:
            ctx = self._sessions.pop(key, None)
            if ctx is not None:
                self._close_context_sync(ctx, cache_key=key)

    def invalidate(self, session_key: str, backend_name: str | None = None, mode: str | None = None) -> None:
        self.destroy(session_key, backend_name=backend_name, mode=mode)

    async def wait_for_release(self, session_key: str | None, mode: str, backend_name: str | None = None) -> None:
        if not session_key:
            return
        cache_key = self._cache_key(session_key, mode, backend_name)
        pending = self._pending_closes.get(cache_key)
        if pending is None:
            return
        try:
            await asyncio.shield(pending)
        finally:
            if pending.done() and self._pending_closes.get(cache_key) is pending:
                self._pending_closes.pop(cache_key, None)

    def owns(self, ctx: SessionContext) -> bool:
        if not ctx.session_key:
            return True
        cache_key = self._cache_key(ctx.session_key, ctx.mode, ctx.backend_name)
        return self._sessions.get(cache_key) is ctx

    def list_sessions(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for ctx in self._sessions.values():
            rows.append(
                {
                    "session_key": ctx.session_key,
                    "mode": ctx.mode,
                    "backend_name": ctx.backend_name,
                    "created_at": ctx.created_at.isoformat(),
                    "last_success_at": ctx.last_success_at.isoformat() if ctx.last_success_at else None,
                    "expires_at": ctx.expires_at.isoformat() if ctx.expires_at else None,
                    "metadata": self._json_safe_copy(ctx.metadata),
                    "state": self._json_safe_copy(ctx.state),
                    "reused": ctx.reused,
                    "last_transition": ctx.last_transition,
                    "rotation_reason": ctx.rotation_reason,
                    "last_preheat_at": ctx.last_preheat_at.isoformat() if ctx.last_preheat_at else None,
                    "last_preheat_status": ctx.last_preheat_status,
                    "age_sec": round(ctx.age_seconds(), 3),
                }
            )
        return rows

    @classmethod
    def _json_safe_copy(cls, value: Any) -> Any:
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, dict):
            return {str(key): cls._json_safe_copy(item) for key, item in value.items()}
        if isinstance(value, list):
            return [cls._json_safe_copy(item) for item in value]
        if isinstance(value, tuple):
            return [cls._json_safe_copy(item) for item in value]
        if isinstance(value, set):
            return [cls._json_safe_copy(item) for item in sorted(value, key=lambda item: repr(item))]
        return copy.deepcopy(value)

    def export_cookie_bundle(self, session_key: str, backend_name: str | None = None) -> dict[str, Any] | None:
        ctx = self._pick_context(session_key, backend_name=backend_name)
        if ctx is None:
            return None
        return {
            "cookies": self._extract_context_cookies(ctx),
            "user_agent": self._extract_context_user_agent(ctx),
            "storage_state": self._extract_context_storage_state(ctx),
            "site_state": copy.deepcopy(ctx.state.get("site_state")),
            "page_referer": str(ctx.state.get("page_referer") or "").strip() or None,
            "diagnostics": self._bundle_diagnostics(ctx),
        }

    def export_state_bundle(self, session_key: str, backend_name: str | None = None) -> dict[str, Any] | None:
        candidates = self._candidate_contexts(session_key, backend_name=backend_name)
        if not candidates:
            return None
        canonical_ctx = self._pick_canonical_context(candidates)
        diagnostic_ctx = self._pick_latest_attempt_context(candidates)
        if diagnostic_ctx is None:
            return None
        return {
            "cookies": self._bundle_cookies(canonical_ctx),
            "user_agent": self._bundle_user_agent(canonical_ctx),
            "storage_state": self._bundle_storage_state(canonical_ctx),
            "site_state": self._bundle_site_state(canonical_ctx),
            "page_referer": self._bundle_page_referer(canonical_ctx),
            "diagnostics": self._bundle_diagnostics(diagnostic_ctx),
        }

    def get_session_client(self, session_key: str, backend_name: str | None = None) -> Any | None:
        ctx = self._pick_context(session_key, backend_name=backend_name)
        return ctx.client if ctx is not None else None

    def record_page_attempt(
        self,
        ctx: SessionContext,
        *,
        final_url: str | None,
        status: int | None,
        challenge_kind: str | None,
        attempt_mode: str,
    ) -> None:
        ctx.state["_last_attempted_at"] = datetime.now(timezone.utc)
        ctx.state["last_final_url"] = final_url
        ctx.state["last_status"] = status
        ctx.state["challenge_kind"] = challenge_kind
        ctx.state["last_attempt_mode"] = attempt_mode

    def record_page_success(self, ctx: SessionContext) -> None:
        self._snapshot_canonical_state(ctx)

    async def record_page_success_async(self, ctx: SessionContext) -> None:
        await self._snapshot_canonical_state_async(ctx)

    def _candidate_contexts(self, session_key: str, backend_name: str | None = None) -> list[SessionContext]:
        return [
            ctx for key, ctx in self._sessions.items() if key[0] == session_key and (backend_name is None or key[2] == backend_name or ctx.mode != "stealth")
        ]

    def _pick_context(self, session_key: str, backend_name: str | None = None) -> SessionContext | None:
        candidates = self._candidate_contexts(session_key, backend_name=backend_name)
        if not candidates:
            return None
        candidates.sort(key=lambda ctx: (ctx.mode != "stealth", ctx.created_at))
        return candidates[0]

    @staticmethod
    def _pick_canonical_context(candidates: list[SessionContext]) -> SessionContext | None:
        success_candidates = [ctx for ctx in candidates if ctx.last_success_at is not None]
        if success_candidates:
            success_candidates.sort(key=lambda ctx: (ctx.last_success_at or datetime.min.replace(tzinfo=timezone.utc), ctx.created_at))
            return success_candidates[-1]
        return None

    @staticmethod
    def _pick_latest_attempt_context(candidates: list[SessionContext]) -> SessionContext | None:
        if not candidates:
            return None
        candidates.sort(key=lambda ctx: (SessionManager._attempt_marker(ctx), ctx.created_at))
        return candidates[-1]

    @staticmethod
    def _attempt_marker(ctx: SessionContext) -> datetime:
        marker = ctx.state.get("_last_attempted_at")
        if isinstance(marker, datetime):
            return marker
        return ctx.created_at

    @staticmethod
    def _cookie_dict_to_list(cookie_jar: Any) -> list[dict[str, Any]]:
        if isinstance(cookie_jar, dict):
            return [{"name": str(key), "value": str(value)} for key, value in cookie_jar.items() if str(key).strip()]
        if isinstance(cookie_jar, list):
            return copy.deepcopy(cookie_jar)
        return []

    @staticmethod
    def _resolve_awaitable_sync(value: Any, *, site: str) -> Any:
        if not inspect.isawaitable(value):
            return value
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            try:
                return asyncio.run(value)
            except Exception as exc:
                suppress(site=site, exc=exc, fallback=None)
                return None
        if inspect.iscoroutine(value):
            value.close()
        suppress(
            site=site,
            exc=RuntimeError("awaitable browser state cannot be resolved from sync API while an event loop is running"),
            fallback=None,
        )
        return None

    @staticmethod
    async def _resolve_awaitable_async(value: Any, *, site: str) -> Any:
        if not inspect.isawaitable(value):
            return value
        try:
            return await value
        except Exception as exc:
            suppress(site=site, exc=exc, fallback=None)
            return None

    async def _extract_context_cookies_async(self, ctx: SessionContext) -> list[dict[str, Any]]:
        if ctx.mode == "http":
            return self._cookie_dict_to_list(ctx.state.get("cookie_jar"))
        return await self._extract_cookies_async(ctx.client)

    async def _extract_context_user_agent_async(self, ctx: SessionContext) -> str | None:
        if ctx.mode == "http":
            ua = str(ctx.state.get("user_agent") or "").strip()
            return ua or None
        return await self._extract_user_agent_async(ctx.client) or str(ctx.state.get("user_agent") or "").strip() or None

    async def _extract_context_storage_state_async(self, ctx: SessionContext) -> dict[str, Any] | None:
        if ctx.mode == "http":
            value = ctx.state.get("storage_state")
            return copy.deepcopy(value) if isinstance(value, dict) else None
        storage_state = await self._extract_storage_state_async(ctx.client)
        if storage_state is not None:
            return storage_state
        value = ctx.state.get("storage_state")
        return copy.deepcopy(value) if isinstance(value, dict) else None

    def _extract_context_cookies(self, ctx: SessionContext) -> list[dict[str, Any]]:
        if ctx.mode == "http":
            return self._cookie_dict_to_list(ctx.state.get("cookie_jar"))
        return self._extract_cookies(ctx.client)

    def _extract_context_user_agent(self, ctx: SessionContext) -> str | None:
        if ctx.mode == "http":
            ua = str(ctx.state.get("user_agent") or "").strip()
            return ua or None
        return self._extract_user_agent(ctx.client) or str(ctx.state.get("user_agent") or "").strip() or None

    def _extract_context_storage_state(self, ctx: SessionContext) -> dict[str, Any] | None:
        if ctx.mode == "http":
            value = ctx.state.get("storage_state")
            return copy.deepcopy(value) if isinstance(value, dict) else None
        storage_state = self._extract_storage_state(ctx.client)
        if storage_state is not None:
            return storage_state
        value = ctx.state.get("storage_state")
        return copy.deepcopy(value) if isinstance(value, dict) else None

    def _bundle_cookies(self, ctx: SessionContext | None) -> list[dict[str, Any]]:
        if ctx is None:
            return []
        if isinstance(ctx.state.get("_canonical_cookies"), list):
            return copy.deepcopy(ctx.state["_canonical_cookies"])
        return self._extract_context_cookies(ctx)

    def _bundle_user_agent(self, ctx: SessionContext | None) -> str | None:
        if ctx is None:
            return None
        ua = str(ctx.state.get("_canonical_user_agent") or "").strip()
        if ua:
            return ua
        return self._extract_context_user_agent(ctx)

    def _bundle_storage_state(self, ctx: SessionContext | None) -> dict[str, Any] | None:
        if ctx is None:
            return None
        if isinstance(ctx.state.get("_canonical_storage_state"), dict):
            return copy.deepcopy(ctx.state["_canonical_storage_state"])
        return self._extract_context_storage_state(ctx)

    @staticmethod
    def _bundle_site_state(ctx: SessionContext | None) -> Any:
        if ctx is None:
            return None
        value = ctx.state.get("_canonical_site_state")
        if value is None:
            value = ctx.state.get("site_state")
        return copy.deepcopy(value)

    @staticmethod
    def _bundle_page_referer(ctx: SessionContext | None) -> str | None:
        if ctx is None:
            return None
        value = str(ctx.state.get("page_referer") or "").strip()
        return value or None

    @staticmethod
    def _bundle_diagnostics(ctx: SessionContext) -> dict[str, Any]:
        diagnostics = {
            "last_final_url": ctx.state.get("last_final_url"),
            "last_status": ctx.state.get("last_status"),
            "challenge_kind": ctx.state.get("challenge_kind"),
            "last_attempt_mode": ctx.state.get("last_attempt_mode"),
        }
        for key in ("solver_name", "solver_ok", "solver_failure_reason", "solver_replay_count"):
            if key in ctx.state and ctx.state.get(key) is not None:
                diagnostics[key] = ctx.state.get(key)
        if ctx.state.get("solver_trace") is not None:
            diagnostics["solver_trace"] = copy.deepcopy(ctx.state.get("solver_trace"))
        return diagnostics

    def _snapshot_canonical_state(self, ctx: SessionContext) -> None:
        final_url = str(ctx.state.get("last_final_url") or "").strip() or None
        if final_url:
            ctx.state["page_referer"] = final_url
        ctx.state["_canonical_cookies"] = copy.deepcopy(self._extract_context_cookies(ctx))
        ctx.state["_canonical_user_agent"] = self._extract_context_user_agent(ctx)
        ctx.state["_canonical_storage_state"] = copy.deepcopy(self._extract_context_storage_state(ctx))
        ctx.state["_canonical_site_state"] = copy.deepcopy(ctx.state.get("site_state"))

    async def _snapshot_canonical_state_async(self, ctx: SessionContext) -> None:
        final_url = str(ctx.state.get("last_final_url") or "").strip() or None
        if final_url:
            ctx.state["page_referer"] = final_url
        ctx.state["_canonical_cookies"] = copy.deepcopy(await self._extract_context_cookies_async(ctx))
        ctx.state["_canonical_user_agent"] = await self._extract_context_user_agent_async(ctx)
        ctx.state["_canonical_storage_state"] = copy.deepcopy(await self._extract_context_storage_state_async(ctx))
        ctx.state["_canonical_site_state"] = copy.deepcopy(ctx.state.get("site_state"))

    @staticmethod
    async def _extract_cookies_async(client: Any) -> list[dict[str, Any]]:
        if client is None:
            return []
        try:
            if isinstance(client, dict):
                direct = client.get("cookies")
                if isinstance(direct, list):
                    return direct
            cookies = getattr(client, "cookies", None)
            if callable(cookies):
                value = await SessionManager._resolve_awaitable_async(cookies(), site="web_access/sessions:extract_cookies_async:client")
                if isinstance(value, list):
                    return value
            if hasattr(cookies, "items"):
                return [{"name": key, "value": value} for key, value in cookies.items()]
            if isinstance(cookies, list):
                return cookies
        except Exception as exc:
            suppress(site="web_access/sessions:extract_cookies_async:client", exc=exc, fallback=None)
        try:
            context = client.get("context") if isinstance(client, dict) else None
            if context is not None and hasattr(context, "cookies"):
                value = await SessionManager._resolve_awaitable_async(context.cookies(), site="web_access/sessions:extract_cookies_async:context")
                return value if isinstance(value, list) else []
        except Exception as exc:
            suppress(site="web_access/sessions:extract_cookies_async:context", exc=exc, fallback=None)
        return []

    @staticmethod
    async def _extract_user_agent_async(client: Any) -> str | None:
        if client is None:
            return None
        try:
            if isinstance(client, dict):
                direct = str(client.get("user_agent") or "").strip()
                if direct:
                    return direct
                page = client.get("page")
                if page is not None and hasattr(page, "evaluate"):
                    value = await SessionManager._resolve_awaitable_async(
                        page.evaluate("() => navigator.userAgent"),
                        site="web_access/sessions:extract_user_agent_async",
                    )
                    return str(value or "").strip() or None
        except Exception as exc:
            suppress(site="web_access/sessions:extract_user_agent_async", exc=exc, fallback=None)
        return None

    @staticmethod
    async def _extract_storage_state_async(client: Any) -> dict[str, Any] | None:
        if client is None:
            return None
        try:
            if isinstance(client, dict):
                direct = client.get("storage_state")
                if isinstance(direct, dict):
                    return direct
            context = client.get("context") if isinstance(client, dict) else None
            if context is not None and hasattr(context, "storage_state"):
                value = await SessionManager._resolve_awaitable_async(
                    context.storage_state(),
                    site="web_access/sessions:extract_storage_state_async",
                )
                if isinstance(value, dict):
                    return value
        except Exception as exc:
            suppress(site="web_access/sessions:extract_storage_state_async", exc=exc, fallback=None)
        return None

    @staticmethod
    def _extract_cookies(client: Any) -> list[dict[str, Any]]:
        if client is None:
            return []
        try:
            if isinstance(client, dict):
                direct = client.get("cookies")
                if isinstance(direct, list):
                    return direct
            cookies = getattr(client, "cookies", None)
            if callable(cookies):
                value = SessionManager._resolve_awaitable_sync(cookies(), site="web_access/sessions:extract_cookies:client")
                if isinstance(value, list):
                    return value
            if hasattr(cookies, "items"):
                return [{"name": key, "value": value} for key, value in cookies.items()]
            if isinstance(cookies, list):
                return cookies
        except Exception as exc:
            suppress(site="web_access/sessions:extract_cookies:client", exc=exc, fallback=None)
        try:
            context = client.get("context") if isinstance(client, dict) else None
            if context is not None and hasattr(context, "cookies"):
                value = SessionManager._resolve_awaitable_sync(context.cookies(), site="web_access/sessions:extract_cookies:context")
                return value if isinstance(value, list) else []
        except Exception as exc:
            suppress(site="web_access/sessions:extract_cookies:context", exc=exc, fallback=None)
        return []

    @staticmethod
    def _extract_user_agent(client: Any) -> str | None:
        if client is None:
            return None
        try:
            if isinstance(client, dict):
                direct = str(client.get("user_agent") or "").strip()
                if direct:
                    return direct
                page = client.get("page")
                if page is not None and hasattr(page, "evaluate"):
                    value = SessionManager._resolve_awaitable_sync(page.evaluate("() => navigator.userAgent"), site="web_access/sessions:extract_user_agent")
                    return str(value or "").strip() or None
        except Exception as exc:
            suppress(site="web_access/sessions:extract_user_agent", exc=exc, fallback=None)
        return None

    @staticmethod
    def _extract_storage_state(client: Any) -> dict[str, Any] | None:
        if client is None:
            return None
        try:
            if isinstance(client, dict):
                direct = client.get("storage_state")
                if isinstance(direct, dict):
                    return direct
            context = client.get("context") if isinstance(client, dict) else None
            if context is not None and hasattr(context, "storage_state"):
                value = SessionManager._resolve_awaitable_sync(context.storage_state(), site="web_access/sessions:extract_storage_state")
                if isinstance(value, dict):
                    return value
        except Exception as exc:
            suppress(site="web_access/sessions:extract_storage_state", exc=exc, fallback=None)
        return None

    @staticmethod
    def _is_benign_close_error(exc: BaseException) -> bool:
        message = str(exc)
        return "Connection closed while reading from the driver" in message

    @classmethod
    def _invoke_close(cls, ctx: SessionContext) -> Any | None:
        try:
            return ctx.close()
        except Exception as exc:
            if cls._is_benign_close_error(exc):
                return None
            raise

    @classmethod
    async def _await_close_result(cls, result: Any) -> None:
        try:
            await result
        except Exception as exc:
            if cls._is_benign_close_error(exc):
                return None
            raise

    def _observe_close_task_result(self, task: asyncio.Task[Any]) -> None:
        try:
            task.result()
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if self._is_benign_close_error(exc):
                return
            suppress(site="web_access/sessions:close_task", exc=exc, fallback=None)

    def _close_context_sync(self, ctx: SessionContext, *, cache_key: tuple[str, str, str | None] | None = None) -> None:
        if ctx.preheat_task is not None and not ctx.preheat_task.done():
            ctx.preheat_task.cancel()
        result = self._invoke_close(ctx)
        if inspect.isawaitable(result):
            wrapped = self._await_close_result(result)
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                asyncio.run(wrapped)
            else:
                task = loop.create_task(wrapped)
                if cache_key is not None:
                    self._pending_closes[cache_key] = task

                def _cleanup(done_task: asyncio.Task[Any], *, key: tuple[str, str, str | None] | None = cache_key) -> None:
                    try:
                        self._observe_close_task_result(done_task)
                    finally:
                        if key is not None and self._pending_closes.get(key) is done_task:
                            self._pending_closes.pop(key, None)

                task.add_done_callback(_cleanup)

    async def close_all(self) -> None:
        for ctx in list(self._sessions.values()):
            if ctx.preheat_task is not None and not ctx.preheat_task.done():
                ctx.preheat_task.cancel()
            result = self._invoke_close(ctx)
            if inspect.isawaitable(result):
                await self._await_close_result(result)
        self._sessions.clear()
