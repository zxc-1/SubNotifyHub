from __future__ import annotations

import asyncio
import inspect
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from web_access.internal_stealth import apply_internal_stealth_defaults
from web_access.models import AccessPolicy, PageRequest
from web_access.sessions import SessionContext

from .cloak_support import (
    RECOVERABLE_OWNER_EXCEPTIONS,
    CloakEffectiveConfig,
    challenge_timeout_ms,
    maybe_await,
)

REQUEST_SCOPED_CONFIG_KEYS = {
    "challenge_click_verify",
    "challenge_max_verify_clicks",
    "challenge_reload_on_clearance",
    "challenge_retry_interval_ms",
    "challenge_verify_max_tabs",
    "challenge_verify_tabs",
    "challenge_wait_ms",
    "network_idle",
    "post_challenge_wait_ms",
    "settle_delay_ms",
    "wait_until",
}


def call_with_supported_kwargs(fn: Any, **kwargs: Any) -> Any:
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(**kwargs)
    if any(param.kind is inspect.Parameter.VAR_KEYWORD for param in signature.parameters.values()):
        return fn(**kwargs)
    supported = {key: value for key, value in kwargs.items() if key in signature.parameters}
    return fn(**supported)


def coerce_bool(value: Any, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


class CloakSessionRuntimeOwner:
    def __init__(
        self,
        *,
        backend_name: str,
        base_ctx: dict[str, Any] | None,
        ensure_binary_ready: Callable[[], str | None],
    ) -> None:
        self.backend_name = backend_name
        self.base_ctx = dict(base_ctx or {})
        self._ensure_binary_ready = ensure_binary_ready

    @staticmethod
    def profile_has_materialized_state(user_data_dir: str | None) -> bool:
        if not user_data_dir:
            return False
        path = Path(user_data_dir)
        if not path.exists():
            return False
        try:
            for child in path.rglob("*"):
                if child.is_file():
                    return True
        except (OSError, RuntimeError, TypeError, ValueError):
            try:
                next(path.iterdir())
                return True
            except (OSError, RuntimeError, StopIteration, TypeError, ValueError):
                return False
        return False

    @staticmethod
    def merge_launch_args(cfg: dict[str, Any], *, first_profile_boot: bool) -> list[str]:
        args = [str(item).strip() for item in (cfg.get("args") or []) if str(item).strip()]
        if first_profile_boot and bool(cfg.get("disable_http2_on_first_run")) and "--disable-http2" not in args:
            args.insert(0, "--disable-http2")
        return args

    @staticmethod
    def resolve_warmup_url(request: PageRequest, cfg: dict[str, Any]) -> str | None:
        explicit = str(cfg.get("warmup_url") or "").strip()
        if explicit:
            return explicit
        strategy = str(cfg.get("warmup_url_strategy") or "referer_or_origin").strip().lower()
        if strategy in {"referer", "referer_or_origin"} and request.referer:
            return request.referer
        if strategy in {"origin", "referer_or_origin", "origin_only"}:
            parsed = urlparse(request.url)
            if parsed.scheme and parsed.netloc:
                return f"{parsed.scheme}://{parsed.netloc}/"
        return None

    @staticmethod
    def context_extra_headers(headers: dict[str, str] | None) -> dict[str, str]:
        raw = dict(headers or {})
        safe: dict[str, str] = {}
        accept_language = str(raw.get("Accept-Language") or "").strip()
        if accept_language:
            safe["Accept-Language"] = accept_language
        return safe

    def build_backend_config(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> dict[str, Any]:
        return {
            **dict(policy.stealth_configs.get(self.backend_name, {})),
            **dict(session_ctx.state.get("stealth_profile") or {}),
            **dict(request.runtime_hints or {}),
        }

    def ensure_runtime_ctx(self, session_ctx: SessionContext) -> dict[str, Any]:
        runtime_ctx = session_ctx.state.get("runtime_ctx")
        if not isinstance(runtime_ctx, dict):
            runtime_ctx = {}
            session_ctx.state["runtime_ctx"] = runtime_ctx
        for key, value in self.base_ctx.items():
            runtime_ctx.setdefault(key, value)
        return runtime_ctx

    def apply_runtime_identity_overrides(self, cfg: dict[str, Any], *, runtime_ctx: dict[str, Any]) -> None:
        explicit_user_agent = str(runtime_ctx.get("browser_user_agent") or self.base_ctx.get("browser_user_agent") or "").strip()
        use_network_user_agent = coerce_bool(
            runtime_ctx.get("browser_use_network_user_agent", cfg.get("use_network_user_agent")),
            default=True,
        )
        cfg["use_network_user_agent"] = use_network_user_agent
        if explicit_user_agent:
            cfg["user_agent"] = explicit_user_agent
        elif use_network_user_agent:
            user_agent = str(runtime_ctx.get("network_user_agent") or self.base_ctx.get("network_user_agent") or "").strip()
            if user_agent:
                cfg["user_agent"] = user_agent

        locale = str(runtime_ctx.get("network_locale") or self.base_ctx.get("network_locale") or "").strip()
        timezone_id = str(runtime_ctx.get("network_timezone_id") or self.base_ctx.get("network_timezone_id") or "").strip()
        if locale:
            cfg["locale"] = locale
        if timezone_id:
            cfg["timezone_id"] = timezone_id
        cfg["proxy"] = (
            str(runtime_ctx.get("network_proxy_url") or self.base_ctx.get("network_proxy_url") or cfg.get("proxy") or "").strip()
            or None
        )

    def apply_runtime_viewport_overrides(self, cfg: dict[str, Any], *, runtime_ctx: dict[str, Any]) -> None:
        viewport = dict(cfg.get("viewport") or {})
        width = runtime_ctx.get("browser_viewport_width", self.base_ctx.get("browser_viewport_width"))
        height = runtime_ctx.get("browser_viewport_height", self.base_ctx.get("browser_viewport_height"))
        if width is not None:
            viewport["width"] = max(320, int(width))
        if height is not None:
            viewport["height"] = max(320, int(height))
        if viewport:
            cfg["viewport"] = viewport

    def apply_headless_override(self, cfg: dict[str, Any], *, runtime_ctx: dict[str, Any]) -> None:
        raw_headless = runtime_ctx.get("browser_headless", self.base_ctx.get("browser_headless"))
        if raw_headless is None:
            raw_headless = os.getenv("CRAWLER_BROWSER_HEADLESS")
        if raw_headless is not None:
            cfg["headless"] = coerce_bool(raw_headless, default=True)

    def effective_config(
        self,
        *,
        session_key: str | None,
        backend_config: dict[str, Any],
        runtime_ctx: dict[str, Any] | None,
    ) -> CloakEffectiveConfig:
        cfg, _, strategies = apply_internal_stealth_defaults(self.backend_name, session_key, backend_config, None)
        runtime = runtime_ctx or {}
        self.apply_runtime_identity_overrides(cfg, runtime_ctx=runtime)
        self.apply_runtime_viewport_overrides(cfg, runtime_ctx=runtime)
        self.apply_headless_override(cfg, runtime_ctx=runtime)
        cfg.setdefault("warmup_url_strategy", "referer_or_origin")
        cfg.setdefault("warmup_wait_until", cfg.get("wait_until", "domcontentloaded"))
        cfg.setdefault("warmup_settle_delay_ms", 1200)
        cfg.setdefault("humanize", False)
        cfg.setdefault("human_preset", "default")
        return CloakEffectiveConfig(values=cfg, internal_strategies=list(strategies))

    async def create_async_session(
        self,
        *,
        session_key: str | None,
        runtime_ctx: dict[str, Any] | None,
        backend_config: dict[str, Any],
    ) -> tuple[dict[str, Any], Callable[[], Any] | None]:
        try:
            import cloakbrowser as cloakbrowser_module
        except ImportError as exc:
            raise ImportError("CloakBrowser is required for stealth mode. Install with `pip install cloakbrowser`.") from exc

        effective = self.effective_config(
            session_key=session_key,
            backend_config=backend_config,
            runtime_ctx=runtime_ctx,
        )
        cfg = effective.values
        strategies = effective.internal_strategies
        await asyncio.to_thread(self._ensure_binary_ready)

        persistent = bool(cfg.get("persistent_context") or session_key or cfg.get("user_data_dir"))
        first_profile_boot = persistent and not self.profile_has_materialized_state(cfg.get("user_data_dir"))
        launch_args = self.merge_launch_args(cfg, first_profile_boot=first_profile_boot)

        launch_kwargs = {
            "headless": bool(cfg.get("headless", True)),
            "proxy": cfg.get("proxy"),
            "args": launch_args or None,
            "stealth_args": bool(cfg.get("stealth_args", True)),
            "locale": cfg.get("locale"),
            "timezone": cfg.get("timezone_id"),
            "geoip": bool(cfg.get("geoip", False)),
            "backend": cfg.get("backend"),
            "humanize": bool(cfg.get("humanize", False)),
            "human_preset": str(cfg.get("human_preset") or "default"),
            "human_config": cfg.get("human_config"),
        }
        launch_kwargs = {key: value for key, value in launch_kwargs.items() if value is not None}

        if persistent:
            launch_persistent_context_async = getattr(cloakbrowser_module, "launch_persistent_context_async", None)
            if launch_persistent_context_async is None:
                raise RuntimeError("Installed cloakbrowser package does not expose launch_persistent_context_async")
            if not cfg.get("user_data_dir"):
                raise RuntimeError("Persistent cloakbrowser session requires user_data_dir")
            persistent_kwargs = {
                **launch_kwargs,
                "user_data_dir": cfg["user_data_dir"],
                "user_agent": cfg.get("user_agent"),
                "viewport": cfg.get("viewport"),
                "color_scheme": cfg.get("color_scheme"),
            }
            persistent_kwargs = {key: value for key, value in persistent_kwargs.items() if value is not None}
            context = await call_with_supported_kwargs(launch_persistent_context_async, **persistent_kwargs)

            async def close() -> None:
                await context.close()

            return {
                "context": context,
                "browser": None,
                "session_key": session_key,
                "stealth_config": cfg,
                "internal_strategies": strategies,
                "persistent_context": True,
                "launch_args": launch_args,
                "first_profile_boot": first_profile_boot,
                "warmup_pending": bool(cfg.get("warmup_enabled")) and first_profile_boot,
                "cookies": [],
                "storage_state": None,
                "user_agent": cfg.get("user_agent"),
            }, close

        launch_async = getattr(cloakbrowser_module, "launch_async", None)
        if launch_async is None:
            raise RuntimeError("Installed cloakbrowser package does not expose launch_async")
        browser = await call_with_supported_kwargs(launch_async, **launch_kwargs)
        context_kwargs = {
            "user_agent": cfg.get("user_agent"),
            "viewport": cfg.get("viewport"),
            "color_scheme": cfg.get("color_scheme"),
        }
        context_kwargs = {key: value for key, value in context_kwargs.items() if value is not None}
        context = await call_with_supported_kwargs(browser.new_context, **context_kwargs)

        async def close() -> None:
            await context.close()
            await browser.close()

        return {
            "context": context,
            "browser": browser,
            "session_key": session_key,
            "stealth_config": cfg,
            "internal_strategies": strategies,
            "persistent_context": False,
            "launch_args": launch_args,
            "first_profile_boot": False,
            "warmup_pending": False,
            "cookies": [],
            "storage_state": None,
            "user_agent": cfg.get("user_agent"),
        }, close

    async def ensure_client_session(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, str], list[str]]:
        backend_config = self.build_backend_config(request=request, session_ctx=session_ctx, policy=policy)
        runtime_ctx = self.ensure_runtime_ctx(session_ctx)
        cfg, merged_headers, strategies = apply_internal_stealth_defaults(
            self.backend_name,
            session_ctx.session_key,
            backend_config,
            request.extra_headers or None,
        )
        if session_ctx.client is None:
            client, close_fn = await self.create_async_session(
                session_key=session_ctx.session_key,
                runtime_ctx=runtime_ctx,
                backend_config=backend_config,
            )
            session_ctx.client = client
            session_ctx._close = close_fn
        else:
            client = session_ctx.client
        return client, cfg, merged_headers, strategies

    def apply_client_config(
        self,
        *,
        session_ctx: SessionContext,
        client: dict[str, Any],
        cfg: dict[str, Any],
        strategies: list[str],
    ) -> tuple[dict[str, Any], list[str]]:
        client_cfg = dict(client.get("stealth_config") or {})
        merged_cfg = dict(client_cfg) if client_cfg else dict(cfg)
        if client_cfg:
            for key, value in cfg.items():
                if key in REQUEST_SCOPED_CONFIG_KEYS or key not in client_cfg:
                    merged_cfg[key] = value
        else:
            merged_cfg = dict(cfg)
        resolved_strategies = list(client.get("internal_strategies") or strategies)
        session_ctx.state["profile_dir"] = merged_cfg.get("user_data_dir")
        session_ctx.state["locale"] = merged_cfg.get("locale")
        session_ctx.state["timezone"] = merged_cfg.get("timezone_id")
        session_ctx.state["proxy"] = merged_cfg.get("proxy")
        if merged_cfg.get("user_agent"):
            session_ctx.state["user_agent"] = merged_cfg.get("user_agent")
        return merged_cfg, resolved_strategies

    async def apply_context_headers(self, context: Any, merged_headers: dict[str, str]) -> dict[str, str]:
        context_headers = self.context_extra_headers(merged_headers)
        if context_headers and hasattr(context, "set_extra_http_headers"):
            await maybe_await(context.set_extra_http_headers(context_headers))
        return context_headers

    async def maybe_run_warmup(
        self,
        *,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
        client: dict[str, Any],
        context: Any,
        session_ctx: SessionContext,
    ) -> tuple[bool, str | None]:
        if not bool(client.get("warmup_pending")):
            return False, None
        warmup_url = self.resolve_warmup_url(request, cfg)
        warmup_performed = False
        warmup_error: str | None = None
        if warmup_url:
            try:
                warmup_performed = await self.preheat_context(
                    context=context,
                    request=request,
                    policy=policy,
                    cfg=cfg,
                )
            except RECOVERABLE_OWNER_EXCEPTIONS as exc:
                warmup_error = type(exc).__name__
        client["warmup_pending"] = False
        session_ctx.state["cloakbrowser_warmed"] = bool(warmup_performed)
        return warmup_performed, warmup_error

    async def preheat_context(
        self,
        *,
        context: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> bool:
        warmup_url = self.resolve_warmup_url(request, cfg)
        if not warmup_url:
            return False
        page = await context.new_page()
        try:
            await page.goto(
                warmup_url,
                timeout=challenge_timeout_ms(request, policy),
                wait_until=str(cfg.get("warmup_wait_until") or cfg.get("wait_until", "domcontentloaded")),
            )
            wait_ms = int(cfg.get("warmup_settle_delay_ms", 0) or 0)
            if wait_ms:
                if hasattr(page, "wait_for_timeout"):
                    await maybe_await(page.wait_for_timeout(wait_ms))
                else:
                    await asyncio.sleep(wait_ms / 1000.0)
            return True
        finally:
            if hasattr(page, "close"):
                await maybe_await(page.close())

    async def capture_context_state(
        self,
        *,
        context: Any,
        page: Any,
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None, str | None]:
        try:
            cookies = await maybe_await(context.cookies()) if hasattr(context, "cookies") else []
        except RECOVERABLE_OWNER_EXCEPTIONS:
            cookies = []
        try:
            storage_state = await maybe_await(context.storage_state()) if hasattr(context, "storage_state") else None
        except RECOVERABLE_OWNER_EXCEPTIONS:
            storage_state = None
        try:
            user_agent = await maybe_await(page.evaluate("() => navigator.userAgent")) if hasattr(page, "evaluate") else None
        except RECOVERABLE_OWNER_EXCEPTIONS:
            user_agent = None
        return cookies, storage_state if isinstance(storage_state, dict) else None, user_agent

    @staticmethod
    def sync_client_snapshot(
        *,
        client: dict[str, Any],
        session_ctx: SessionContext,
        cookies: list[dict[str, Any]],
        storage_state: dict[str, Any] | None,
        user_agent: str | None,
    ) -> None:
        client["cookies"] = cookies if isinstance(cookies, list) else []
        client["storage_state"] = storage_state
        if user_agent:
            client["user_agent"] = user_agent
        session_ctx.state["storage_state"] = client.get("storage_state")
        if client.get("user_agent"):
            session_ctx.state["user_agent"] = client.get("user_agent")
