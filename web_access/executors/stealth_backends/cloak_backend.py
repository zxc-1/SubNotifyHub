from __future__ import annotations

import asyncio
import inspect
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from core.exceptions.base import ExternalServiceError
from core.logging import get_biz_logger
from core.suppress import suppress
from crawler.utils.anti_bot import looks_like_challenge
from web_access.internal_stealth import apply_internal_stealth_defaults, artifact_path
from web_access.models import AccessPolicy, PageRequest
from web_access.sessions import SessionContext

from .base import BaseStealthBackend, StealthRunResult
from .cloak_support import (
    ChallengeResolutionState,
    ChallengeTraceState,
    CloakEffectiveConfig,
    build_challenge_trace,
    coerce_bool,
)
from .common import ADULT_GATE_SELECTORS, looks_like_adult_gate_payload

biz = get_biz_logger(__name__)


def _call_with_supported_kwargs(fn: Callable[..., Any], **kwargs: Any) -> Any:
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(**kwargs)
    if any(param.kind is inspect.Parameter.VAR_KEYWORD for param in signature.parameters.values()):
        return fn(**kwargs)
    supported = {key: value for key, value in kwargs.items() if key in signature.parameters}
    return fn(**supported)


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


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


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


class CloakBrowserStealthBackend(BaseStealthBackend):
    name = "cloakbrowser"

    async def _maybe_pass_adult_gate(self, page: Any, *, timeout_ms: int) -> tuple[bool, str | None]:
        for selector in ADULT_GATE_SELECTORS:
            try:
                locator = page.locator(selector)
                count = await _maybe_await(locator.count()) if hasattr(locator, "count") else 0
                if int(count or 0) <= 0:
                    continue
                await _maybe_await(locator.first.click(timeout=min(timeout_ms, 8_000)))
                if hasattr(page, "wait_for_load_state"):
                    try:
                        await _maybe_await(page.wait_for_load_state("domcontentloaded", timeout=min(timeout_ms, 15_000)))
                    except Exception as exc:
                        suppress(site="web_access/cloak_backend:adult_gate_wait_for_load", exc=exc, fallback=None)
                if hasattr(page, "wait_for_timeout"):
                    await _maybe_await(page.wait_for_timeout(600))
                else:
                    await asyncio.sleep(0.6)
                return True, selector
            except Exception:
                continue
        return False, None

    @staticmethod
    def _profile_has_materialized_state(user_data_dir: str | None) -> bool:
        if not user_data_dir:
            return False
        path = Path(user_data_dir)
        if not path.exists():
            return False
        try:
            for child in path.rglob("*"):
                if child.is_file():
                    return True
        except Exception:
            try:
                next(path.iterdir())
                return True
            except Exception:
                return False
        return False

    @staticmethod
    def _merge_launch_args(cfg: dict[str, Any], *, first_profile_boot: bool) -> list[str]:
        args = [str(item).strip() for item in (cfg.get("args") or []) if str(item).strip()]
        if first_profile_boot and bool(cfg.get("disable_http2_on_first_run")) and "--disable-http2" not in args:
            args.insert(0, "--disable-http2")
        return args

    @staticmethod
    def _resolve_warmup_url(request: PageRequest, cfg: dict[str, Any]) -> str | None:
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
    def _context_extra_headers(headers: dict[str, str] | None) -> dict[str, str]:
        raw = dict(headers or {})
        safe: dict[str, str] = {}
        accept_language = str(raw.get("Accept-Language") or "").strip()
        if accept_language:
            safe["Accept-Language"] = accept_language
        return safe

    @staticmethod
    def _host_from_url(value: str) -> str:
        try:
            return str(urlparse(str(value or "")).hostname or "").strip().lower()
        except Exception:
            return ""

    @staticmethod
    def _host_matches(cookie_domain: str, host: str) -> bool:
        dom = str(cookie_domain or "").strip().lstrip(".").lower()
        tgt = str(host or "").strip().lstrip(".").lower()
        if not dom or not tgt:
            return False
        return dom == tgt or tgt.endswith("." + dom) or dom.endswith("." + tgt)

    @staticmethod
    def _looks_like_challenge_payload(*, html: str | None, text: str | None, title: str | None) -> bool:
        haystack = " ".join(part for part in (title, text, html) if part).lower()
        if any(marker in haystack for marker in _STRONG_CHALLENGE_MARKERS):
            return True
        if "challenge" in haystack and "cloudflare" in haystack:
            return True
        if "attention required" in haystack and "cloudflare" in haystack:
            return True
        if any(marker in haystack for marker in _CHALLENGE_MARKERS):
            return True
        # Keep compatibility with the shared helper for non-short-body signals only.
        if looks_like_challenge(haystack) and len(haystack) >= 200:
            return True
        return False

    @staticmethod
    async def _read_page_payload(page: Any, *, timeout_ms: int) -> tuple[str | None, str | None, str | None]:
        try:
            html = await _maybe_await(page.content())
        except Exception:
            html = None
        try:
            text = await _maybe_await(page.locator("body").inner_text(timeout=timeout_ms))
        except Exception:
            text = None
        try:
            title = await _maybe_await(page.title())
        except Exception:
            title = None
        return html, text, title

    @staticmethod
    async def _context_cookies(context: Any) -> list[dict[str, Any]]:
        if context is None or not hasattr(context, "cookies"):
            return []
        try:
            cookies = await _maybe_await(context.cookies())
        except Exception:
            return []
        return cookies if isinstance(cookies, list) else []

    async def _has_clearance_cookie(self, context: Any, *, host: str) -> bool:
        cookies = await self._context_cookies(context)
        for cookie in cookies:
            if not isinstance(cookie, dict):
                continue
            if str(cookie.get("name") or "").strip().lower() != "cf_clearance":
                continue
            if self._host_matches(str(cookie.get("domain") or ""), host):
                return True
        return False

    @staticmethod
    async def _locator_count(locator: Any) -> int:
        if locator is None or not hasattr(locator, "count"):
            return 0
        try:
            value = await _maybe_await(locator.count())
        except Exception:
            return 0
        try:
            return int(value or 0)
        except Exception:
            return 0

    @staticmethod
    def _target_name(target: Any) -> str:
        name = getattr(target, "name", None)
        if isinstance(name, str) and name.strip():
            return name.strip()
        url = getattr(target, "url", None)
        if isinstance(url, str) and url.strip():
            return url.strip()
        return target.__class__.__name__.lower()

    @classmethod
    def _iter_frames(cls, page: Any) -> list[Any]:
        raw = getattr(page, "frames", None)
        if raw is None:
            return []
        frames = raw() if callable(raw) else raw
        if not isinstance(frames, (list, tuple)):
            return []
        return [frame for frame in frames if frame is not None]

    @classmethod
    async def _click_target_selectors(
        cls,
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
            except Exception:
                continue
            if await cls._locator_count(locator) <= 0:
                continue
            try:
                await _maybe_await(locator.click(timeout=min(timeout_ms, 1_500)))
                click_attempts += 1
                click_methods.append(f"{label}:{selector}")
                return click_attempts, click_methods
            except Exception:
                continue
        return click_attempts, click_methods

    @classmethod
    async def _extract_turnstile_token_from_target(cls, target: Any, *, label: str) -> tuple[str | None, str | None]:
        if target is None or not hasattr(target, "locator"):
            return None, None
        try:
            locator = target.locator(_TURNSTILE_TOKEN_SELECTOR)
        except Exception:
            return None, None
        if await cls._locator_count(locator) <= 0:
            return None, None
        if not hasattr(locator, "get_attribute"):
            return None, None
        try:
            value = await _maybe_await(locator.get_attribute("value"))
        except Exception:
            return None, None
        token = str(value or "").strip()
        if not token:
            return None, None
        return token, f"{label}:{_TURNSTILE_TOKEN_SELECTOR}"

    @classmethod
    async def _extract_turnstile_token(cls, page: Any) -> tuple[str | None, str | None]:
        token, source = await cls._extract_turnstile_token_from_target(page, label="page")
        if token:
            return token, source
        for frame in cls._iter_frames(page):
            frame_label = f"frame:{cls._target_name(frame)}"
            token, source = await cls._extract_turnstile_token_from_target(frame, label=frame_label)
            if token:
                return token, source
        return None, None

    @classmethod
    async def _turnstile_iframe_seen(cls, page: Any) -> bool:
        if page is None or not hasattr(page, "locator"):
            return False
        try:
            locator = page.locator("iframe[src*='turnstile']")
        except Exception:
            locator = None
        if locator is not None and await cls._locator_count(locator) > 0:
            return True
        for frame in cls._iter_frames(page):
            if "turnstile" in cls._target_name(frame).lower():
                return True
        return False

    @staticmethod
    def _build_challenge_trace(page: Any) -> ChallengeTraceState:
        return build_challenge_trace(page)

    async def _click_verify_widget(self, page: Any, *, timeout_ms: int, cfg: dict[str, Any]) -> tuple[int, list[str]]:
        if not bool(cfg.get("challenge_click_verify", True)):
            return 0, []

        click_attempts, click_methods = await self._click_target_selectors(
            page,
            selectors=_VERIFY_SELECTORS,
            timeout_ms=timeout_ms,
            label="locator",
        )
        if click_attempts:
            return click_attempts, click_methods

        for frame in self._iter_frames(page):
            frame_attempts, frame_methods = await self._click_target_selectors(
                frame,
                selectors=_FRAME_VERIFY_SELECTORS,
                timeout_ms=timeout_ms,
                label=f"frame:{self._target_name(frame)}",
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
                await _maybe_await(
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
        except Exception:
            suppress(site="web_access/cloak_backend:prime_keyboard_verify_focus", exc=None, fallback=None)

        start_tabs = max(1, int(cfg.get("challenge_verify_tabs") or 1))
        end_tabs = max(start_tabs, int(cfg.get("challenge_verify_max_tabs") or 3))
        for tab_count in range(start_tabs, end_tabs + 1):
            try:
                for _ in range(tab_count):
                    await _maybe_await(keyboard.press("Tab"))
                await _maybe_await(keyboard.press("Space"))
                click_attempts += 1
                click_methods.append(f"keyboard:{tab_count}")
                return click_attempts, click_methods
            except Exception:
                continue
        return click_attempts, click_methods

    @staticmethod
    def _challenge_timeout_ms(request: PageRequest, policy: AccessPolicy) -> int:
        return int(request.timeout_ms or policy.timeout_ms or 15_000)

    async def _initial_challenge_state(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> ChallengeResolutionState:
        timeout_ms = self._challenge_timeout_ms(request, policy)
        html, text, title = await self._read_page_payload(page, timeout_ms=timeout_ms)
        token, token_source = await self._extract_turnstile_token(page)
        return ChallengeResolutionState(
            html=html,
            text=text,
            title=title,
            challenge_detected=self._looks_like_challenge_payload(html=html, text=text, title=title),
            challenge_resolved=not self._looks_like_challenge_payload(html=html, text=text, title=title),
            challenge_clearance_seen=False,
            challenge_reload_attempted=False,
            challenge_wait_attempted=self._looks_like_challenge_payload(html=html, text=text, title=title),
            challenge_click_attempts=0,
            challenge_click_methods=[],
            challenge_title_before=title,
            challenge_title_after=title,
            turnstile_token=token,
            turnstile_token_source=token_source,
            turnstile_iframe_seen=await self._turnstile_iframe_seen(page),
            challenge_frame_count=len(self._iter_frames(page)),
        )

    async def _wait_for_challenge_poll(self, page: Any, *, poll_interval_ms: int, challenge_wait_ms: int) -> None:
        if hasattr(page, "wait_for_timeout"):
            await _maybe_await(page.wait_for_timeout(poll_interval_ms))
        else:
            await asyncio.sleep(poll_interval_ms / 1000.0)
        if not hasattr(page, "wait_for_load_state"):
            return
        try:
            await _maybe_await(page.wait_for_load_state("domcontentloaded", timeout=min(1_500, challenge_wait_ms)))
        except Exception as exc:
            suppress(site="web_access/cloak_backend:challenge_wait_for_load", exc=exc, fallback=None)

    async def _refresh_challenge_state(self, page: Any, *, timeout_ms: int, state: ChallengeResolutionState) -> None:
        state.html, state.text, state.title = await self._read_page_payload(page, timeout_ms=timeout_ms)
        token, token_source = await self._extract_turnstile_token(page)
        if token:
            state.turnstile_token = token
            state.turnstile_token_source = token_source
        state.challenge_title_after = state.title

    async def _maybe_reload_after_clearance(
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
            await _maybe_await(
                page.reload(
                    wait_until=cfg.get("wait_until", "domcontentloaded"),
                    timeout=min(max(timeout_ms, 3_000), 12_000),
                )
            )
        except Exception as exc:
            suppress(site="web_access/cloak_backend:reload_after_clearance", exc=exc, fallback=None)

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
        if state.challenge_click_attempts < max_click_attempts:
            attempted, methods = await self._click_verify_widget(page, timeout_ms=timeout_ms, cfg=cfg)
            state.challenge_click_attempts += attempted
            state.challenge_click_methods.extend(methods)
            token, token_source = await self._extract_turnstile_token(page)
            if token:
                state.turnstile_token = token
                state.turnstile_token_source = token_source

        await self._wait_for_challenge_poll(page, poll_interval_ms=poll_interval_ms, challenge_wait_ms=challenge_wait_ms)
        if host and not state.challenge_clearance_seen and await self._has_clearance_cookie(context, host=host):
            state.challenge_clearance_seen = True
        await self._maybe_reload_after_clearance(
            page=page,
            cfg=cfg,
            timeout_ms=timeout_ms,
            reload_on_clearance=reload_on_clearance,
            state=state,
        )
        await self._refresh_challenge_state(page, timeout_ms=timeout_ms, state=state)
        if self._looks_like_challenge_payload(html=state.html, text=state.text, title=state.title):
            return False
        state.challenge_resolved = True
        return True

    async def _resolve_challenge(
        self,
        *,
        page: Any,
        context: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> tuple[str | None, str | None, str | None, ChallengeResolutionState]:
        timeout_ms = self._challenge_timeout_ms(request, policy)
        challenge_wait_ms = max(1_000, int((request.runtime_hints or {}).get("challenge_wait_ms") or cfg.get("challenge_wait_ms") or timeout_ms))
        poll_interval_ms = max(250, int(cfg.get("challenge_retry_interval_ms") or 700))
        max_click_attempts = max(1, int(cfg.get("challenge_max_verify_clicks") or 3))
        reload_on_clearance = bool(cfg.get("challenge_reload_on_clearance", True))
        host = self._host_from_url(request.url) or self._host_from_url(str(getattr(page, "url", "") or ""))
        state = await self._initial_challenge_state(page=page, request=request, policy=policy, cfg=cfg)
        if not state.challenge_detected:
            return state.html, state.text, state.title, state

        loop = asyncio.get_running_loop()
        deadline = loop.time() + (challenge_wait_ms / 1000.0)

        while loop.time() < deadline:
            if await self._challenge_resolution_round(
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

    def _apply_runtime_identity_overrides(
        self,
        cfg: dict[str, Any],
        *,
        runtime_ctx: dict[str, Any],
    ) -> None:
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
        cfg["proxy"] = str(runtime_ctx.get("network_proxy_url") or self.base_ctx.get("network_proxy_url") or cfg.get("proxy") or "").strip() or None

    def _apply_runtime_viewport_overrides(self, cfg: dict[str, Any], *, runtime_ctx: dict[str, Any]) -> None:
        viewport = dict(cfg.get("viewport") or {})
        width = runtime_ctx.get("browser_viewport_width", self.base_ctx.get("browser_viewport_width"))
        height = runtime_ctx.get("browser_viewport_height", self.base_ctx.get("browser_viewport_height"))
        if width is not None:
            viewport["width"] = max(320, int(width))
        if height is not None:
            viewport["height"] = max(320, int(height))
        if viewport:
            cfg["viewport"] = viewport

    def _apply_headless_override(self, cfg: dict[str, Any], *, runtime_ctx: dict[str, Any]) -> None:
        raw_headless = runtime_ctx.get("browser_headless", self.base_ctx.get("browser_headless"))
        if raw_headless is None:
            raw_headless = os.getenv("CRAWLER_BROWSER_HEADLESS")
        if raw_headless is not None:
            cfg["headless"] = coerce_bool(raw_headless, default=True)

    def _effective_config(
        self,
        *,
        session_key: str | None,
        backend_config: dict[str, Any],
        runtime_ctx: dict[str, Any] | None,
    ) -> CloakEffectiveConfig:
        cfg, _, strategies = apply_internal_stealth_defaults(self.name, session_key, backend_config, None)
        runtime = runtime_ctx or {}
        self._apply_runtime_identity_overrides(cfg, runtime_ctx=runtime)
        self._apply_runtime_viewport_overrides(cfg, runtime_ctx=runtime)
        self._apply_headless_override(cfg, runtime_ctx=runtime)
        cfg.setdefault("warmup_url_strategy", "referer_or_origin")
        cfg.setdefault("warmup_wait_until", cfg.get("wait_until", "domcontentloaded"))
        cfg.setdefault("warmup_settle_delay_ms", 1200)
        cfg.setdefault("humanize", False)
        cfg.setdefault("human_preset", "default")
        return CloakEffectiveConfig(values=cfg, internal_strategies=list(strategies))

    async def _create_async_session(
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

        effective = self._effective_config(
            session_key=session_key,
            backend_config=backend_config,
            runtime_ctx=runtime_ctx,
        )
        cfg = effective.values
        strategies = effective.internal_strategies
        await asyncio.to_thread(_ensure_cloakbrowser_binary_ready)

        persistent = bool(cfg.get("persistent_context") or session_key or cfg.get("user_data_dir"))
        first_profile_boot = persistent and not self._profile_has_materialized_state(cfg.get("user_data_dir"))
        launch_args = self._merge_launch_args(cfg, first_profile_boot=first_profile_boot)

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
            context = await _call_with_supported_kwargs(launch_persistent_context_async, **persistent_kwargs)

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
        browser = await _call_with_supported_kwargs(launch_async, **launch_kwargs)
        context_kwargs = {
            "user_agent": cfg.get("user_agent"),
            "viewport": cfg.get("viewport"),
            "color_scheme": cfg.get("color_scheme"),
        }
        context_kwargs = {key: value for key, value in context_kwargs.items() if value is not None}
        context = await _call_with_supported_kwargs(browser.new_context, **context_kwargs)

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

    def _build_backend_config(self, *, request: PageRequest, session_ctx: SessionContext, policy: AccessPolicy) -> dict[str, Any]:
        return {
            **dict(policy.stealth_configs.get(self.name, {})),
            **dict(session_ctx.state.get("stealth_profile") or {}),
            **dict(request.runtime_hints or {}),
        }

    def _ensure_runtime_ctx(self, session_ctx: SessionContext) -> dict[str, Any]:
        runtime_ctx = session_ctx.state.get("runtime_ctx")
        if not isinstance(runtime_ctx, dict):
            runtime_ctx = {}
            session_ctx.state["runtime_ctx"] = runtime_ctx
        for key, value in self.base_ctx.items():
            runtime_ctx.setdefault(key, value)
        return runtime_ctx

    async def _ensure_client_session(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, str], list[str]]:
        backend_config = self._build_backend_config(request=request, session_ctx=session_ctx, policy=policy)
        runtime_ctx = self._ensure_runtime_ctx(session_ctx)
        cfg, merged_headers, strategies = apply_internal_stealth_defaults(
            self.name,
            session_ctx.session_key,
            backend_config,
            request.extra_headers or None,
        )
        if session_ctx.client is None:
            client, close_fn = await self._create_async_session(
                session_key=session_ctx.session_key,
                runtime_ctx=runtime_ctx,
                backend_config=backend_config,
            )
            session_ctx.client = client
            session_ctx._close = close_fn
        else:
            client = session_ctx.client
        return client, cfg, merged_headers, strategies

    def _apply_client_config(
        self,
        *,
        session_ctx: SessionContext,
        client: dict[str, Any],
        cfg: dict[str, Any],
        strategies: list[str],
    ) -> tuple[dict[str, Any], list[str]]:
        client_cfg = dict(client.get("stealth_config") or {})
        for key, value in client_cfg.items():
            cfg.setdefault(key, value)
        resolved_strategies = list(client.get("internal_strategies") or strategies)
        session_ctx.state["profile_dir"] = cfg.get("user_data_dir")
        session_ctx.state["locale"] = cfg.get("locale")
        session_ctx.state["timezone"] = cfg.get("timezone_id")
        session_ctx.state["proxy"] = cfg.get("proxy")
        if cfg.get("user_agent"):
            session_ctx.state["user_agent"] = cfg.get("user_agent")
        return cfg, resolved_strategies

    async def _apply_context_headers(self, context: Any, merged_headers: dict[str, str]) -> dict[str, str]:
        context_headers = self._context_extra_headers(merged_headers)
        if context_headers and hasattr(context, "set_extra_http_headers"):
            await _maybe_await(context.set_extra_http_headers(context_headers))
        return context_headers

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
        if not bool(client.get("warmup_pending")):
            return False, None
        warmup_url = self._resolve_warmup_url(request, cfg)
        warmup_performed = False
        warmup_error: str | None = None
        if warmup_url:
            warm_page = await context.new_page()
            try:
                await warm_page.goto(
                    warmup_url,
                    timeout=self._challenge_timeout_ms(request, policy),
                    wait_until=str(cfg.get("warmup_wait_until") or cfg.get("wait_until", "domcontentloaded")),
                )
                warmup_wait_ms = int(cfg.get("warmup_settle_delay_ms", 0) or 0)
                if warmup_wait_ms:
                    if hasattr(warm_page, "wait_for_timeout"):
                        await _maybe_await(warm_page.wait_for_timeout(warmup_wait_ms))
                    else:
                        await asyncio.sleep(warmup_wait_ms / 1000.0)
                warmup_performed = True
            except Exception as exc:
                warmup_error = type(exc).__name__
            finally:
                if hasattr(warm_page, "close"):
                    await _maybe_await(warm_page.close())
        client["warmup_pending"] = False
        session_ctx.state["cloakbrowser_warmed"] = bool(warmup_performed)
        return warmup_performed, warmup_error

    async def _navigate_page(
        self,
        *,
        page: Any,
        request: PageRequest,
        policy: AccessPolicy,
        cfg: dict[str, Any],
    ) -> tuple[bool, bool]:
        goto_kwargs: dict[str, Any] = {
            "timeout": self._challenge_timeout_ms(request, policy),
            "wait_until": cfg.get("wait_until", "domcontentloaded"),
        }
        if request.referer:
            goto_kwargs["referer"] = str(request.referer)
        await page.goto(request.url, **goto_kwargs)

        network_idle_wait_attempted = bool(cfg.get("network_idle") and hasattr(page, "wait_for_load_state"))
        network_idle_wait_timed_out = False
        if network_idle_wait_attempted:
            try:
                await _maybe_await(page.wait_for_load_state("networkidle", timeout=self._challenge_timeout_ms(request, policy)))
            except Exception:
                network_idle_wait_timed_out = True

        post_challenge_wait_ms = int(cfg.get("post_challenge_wait_ms", 0) or 0)
        if post_challenge_wait_ms:
            if hasattr(page, "wait_for_timeout"):
                await _maybe_await(page.wait_for_timeout(post_challenge_wait_ms))
            else:
                await asyncio.sleep(post_challenge_wait_ms / 1000.0)
        return network_idle_wait_attempted, network_idle_wait_timed_out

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
        adult_gate_detected = looks_like_adult_gate_payload(html=html, text=text, title=title)
        adult_gate_passed = False
        adult_gate_selector: str | None = None
        if adult_gate_detected:
            try:
                adult_gate_passed, adult_gate_selector = await self._maybe_pass_adult_gate(
                    page,
                    timeout_ms=self._challenge_timeout_ms(request, policy),
                )
            except (ExternalServiceError, OSError, TimeoutError, ValueError) as exc:
                biz.warn_once(
                    "⚠️ adult gate 处理已降级：验证页处理失败，已返回未通过状态。",
                    key="web_access:adult_gate_degraded",
                    site="cloak_backend._maybe_handle_adult_gate",
                    reason=type(exc).__name__,
                )
                return html, text, title, True, False, None
            if adult_gate_passed:
                html, text, title = await self._read_page_payload(page, timeout_ms=self._challenge_timeout_ms(request, policy))
        return html, text, title, adult_gate_detected, adult_gate_passed, adult_gate_selector

    async def _wait_for_selector_if_needed(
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
                await _maybe_await(page.wait_for_selector(request.wait_selector, timeout=self._challenge_timeout_ms(request, policy)))
                selector_found = True
            except Exception as exc:
                selector_wait_error = type(exc).__name__
        return selector_found, selector_wait_error, selector_wait_attempted

    async def _capture_context_state(self, *, context: Any, page: Any) -> tuple[list[dict[str, Any]], dict[str, Any] | None, str | None]:
        try:
            cookies = await _maybe_await(context.cookies()) if hasattr(context, "cookies") else []
        except Exception:
            cookies = []
        try:
            storage_state = await _maybe_await(context.storage_state()) if hasattr(context, "storage_state") else None
        except Exception:
            storage_state = None
        try:
            user_agent = await _maybe_await(page.evaluate("() => navigator.userAgent")) if hasattr(page, "evaluate") else None
        except Exception:
            user_agent = None
        return cookies, storage_state if isinstance(storage_state, dict) else None, user_agent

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
        cfg, strategies = self._apply_client_config(session_ctx=session_ctx, client=client, cfg=cfg, strategies=strategies)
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
        try:
            network_idle_wait_attempted, network_idle_wait_timed_out = await self._navigate_page(
                page=page,
                request=request,
                policy=policy,
                cfg=cfg,
            )
            html, text, title, challenge_state = await self._resolve_challenge(
                page=page,
                context=context,
                request=request,
                policy=policy,
                cfg=cfg,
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
            settle_delay_ms = int(cfg.get("settle_delay_ms", 0) or 0)
            if settle_delay_ms:
                if hasattr(page, "wait_for_timeout"):
                    await _maybe_await(page.wait_for_timeout(settle_delay_ms))
                else:
                    await asyncio.sleep(settle_delay_ms / 1000.0)
            html, text, title = await self._read_page_payload(
                page,
                timeout_ms=self._challenge_timeout_ms(request, policy),
            )
            cookies, storage_state, user_agent = await self._capture_context_state(context=context, page=page)
        except (ExternalServiceError, OSError, TimeoutError, ValueError) as exc:
            shot = artifact_path("screenshot", self.name, session_ctx.session_key)
            if shot and hasattr(page, "screenshot"):
                try:
                    await _maybe_await(page.screenshot(path=shot))
                except (OSError, RuntimeError, TimeoutError, ValueError):
                    shot = None
            detail = f"; screenshot={shot}" if shot else ""
            raise RuntimeError(f"CloakBrowser navigation failed{detail}") from exc
        finally:
            if hasattr(page, "close"):
                await _maybe_await(page.close())

        client["cookies"] = cookies if isinstance(cookies, list) else []
        client["storage_state"] = storage_state
        if user_agent:
            client["user_agent"] = user_agent
        session_ctx.state["storage_state"] = client.get("storage_state")
        if client.get("user_agent"):
            session_ctx.state["user_agent"] = client.get("user_agent")

        return StealthRunResult(
            final_url=getattr(page, "url", request.url),
            status=None,
            html=html,
            text=text,
            title=title,
            transport_ok=True,
            raw=client,
            metadata={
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
                "adult_gate_detected": adult_gate_detected,
                "adult_gate_passed": adult_gate_passed,
                "adult_gate_selector": adult_gate_selector,
                **challenge_trace.to_metadata(),
                **challenge_state.to_metadata(),
            },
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
        backend_config = {
            **dict(policy.stealth_configs.get(self.name, {})),
            **dict(session_ctx.state.get("stealth_profile") or {}),
            **dict(request.runtime_hints or {}),
        }
        runtime_ctx = session_ctx.state.get("runtime_ctx")
        cfg = self._effective_config(
            session_key=session_ctx.session_key,
            backend_config=backend_config,
            runtime_ctx=runtime_ctx if isinstance(runtime_ctx, dict) else None,
        ).values
        warmup_url = self._resolve_warmup_url(request, cfg)
        if not warmup_url:
            return False
        page = await context.new_page()
        try:
            await page.goto(
                warmup_url,
                timeout=int(request.timeout_ms or policy.timeout_ms or 15000),
                wait_until=str(cfg.get("warmup_wait_until") or cfg.get("wait_until", "domcontentloaded")),
            )
            wait_ms = int(cfg.get("warmup_settle_delay_ms", 0) or 0)
            if wait_ms:
                if hasattr(page, "wait_for_timeout"):
                    await _maybe_await(page.wait_for_timeout(wait_ms))
                else:
                    await asyncio.sleep(wait_ms / 1000.0)
            return True
        finally:
            if hasattr(page, "close"):
                await _maybe_await(page.close())
