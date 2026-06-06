from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from core.suppress import suppress
from web_access.internal_stealth import apply_internal_stealth_defaults, artifact_path
from web_access.models import AccessPolicy, PageRequest
from web_access.sessions import SessionContext

from .base import StealthRunResult
from .cloak_backend import CloakBrowserStealthBackend


def _coerce_bool(value: Any, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if not text:
        return default
    return text not in {"0", "false", "no", "off"}


def _coerce_int(value: Any, *, default: int, minimum: int = 0) -> int:
    try:
        return max(int(value), minimum)
    except Exception:
        return max(default, minimum)


def _normalize_proxy(raw_proxy: str | None) -> dict[str, str] | None:
    raw = str(raw_proxy or "").strip()
    if not raw:
        return None
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.hostname:
        return {"url": raw}
    server = f"{parsed.scheme}://{parsed.hostname}"
    if parsed.port:
        server += f":{parsed.port}"
    proxy: dict[str, str] = {"url": server}
    if parsed.username:
        proxy["username"] = unquote(parsed.username)
    if parsed.password:
        proxy["password"] = unquote(parsed.password)
    return proxy


def _create_proxy_extension(proxy: dict[str, str]) -> str:
    parsed = urlparse(str(proxy["url"]))
    scheme = parsed.scheme
    host = parsed.hostname
    port = parsed.port
    username = proxy["username"]
    password = proxy["password"]
    scheme_js = json.dumps(scheme)
    host_js = json.dumps(host)
    username_js = json.dumps(username)
    password_js = json.dumps(password)
    manifest = {
        "version": "1.0.0",
        "manifest_version": 3,
        "name": "Chrome Proxy",
        "permissions": ["proxy", "tabs", "storage", "webRequest", "webRequestAuthProvider"],
        "host_permissions": ["<all_urls>"],
        "background": {"service_worker": "background.js"},
        "minimum_chrome_version": "76.0.0",
    }
    background = f"""
var config = {{
    mode: "fixed_servers",
    rules: {{
        singleProxy: {{
            scheme: {scheme_js},
            host: {host_js},
            port: {int(port or 80)}
        }},
        bypassList: ["localhost"]
    }}
}};

chrome.proxy.settings.set({{value: config, scope: "regular"}}, function() {{}});

function callbackFn(details) {{
    return {{
        authCredentials: {{
            username: {username_js},
            password: {password_js}
        }}
    }};
}}

chrome.webRequest.onAuthRequired.addListener(
    callbackFn,
    {{ urls: ["<all_urls>"] }},
    ["blocking"]
);
""".strip()
    proxy_dir = Path(tempfile.mkdtemp(prefix="web_access_uc_proxy_"))
    (proxy_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (proxy_dir / "background.js").write_text(background, encoding="utf-8")
    return str(proxy_dir)


class UndetectedChromedriverBackend(CloakBrowserStealthBackend):
    name = "undetected_chromedriver"

    @staticmethod
    def _build_backend_config(
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
        backend_name: str,
    ) -> dict[str, Any]:
        return {
            **dict(policy.stealth_configs.get(backend_name, {})),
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

    async def _ensure_driver_client(
        self,
        *,
        session_ctx: SessionContext,
        cfg: dict[str, Any],
        merged_headers: dict[str, str],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if session_ctx.client is None:
            client, close_fn = await asyncio.to_thread(
                self._launch_driver,
                cfg=cfg,
                merged_headers=merged_headers,
            )
            session_ctx.client = client
            session_ctx._close = close_fn
            return client, cfg
        client = session_ctx.client
        return client, {**dict(client.get("stealth_config") or {}), **cfg}

    @staticmethod
    def _sync_session_state(session_ctx: SessionContext, cfg: dict[str, Any], client: dict[str, Any]) -> None:
        session_ctx.state["profile_dir"] = str(cfg.get("user_data_dir") or "")
        session_ctx.state["locale"] = cfg.get("locale")
        session_ctx.state["timezone"] = cfg.get("timezone_id")
        session_ctx.state["proxy"] = cfg.get("proxy")
        if cfg.get("user_agent"):
            session_ctx.state["user_agent"] = cfg.get("user_agent")
        session_ctx.state["storage_state"] = None
        if client.get("user_agent"):
            session_ctx.state["user_agent"] = client.get("user_agent")

    def _build_run_metadata(
        self,
        *,
        cfg: dict[str, Any],
        strategies: list[str],
        session_ctx: SessionContext,
        result: dict[str, Any],
        warmup_performed: bool,
        warmup_error: str | None,
        client: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "engine": self.name,
            "internal_strategies": strategies,
            "configured_user_agent": cfg.get("user_agent"),
            "use_network_user_agent": bool(cfg.get("use_network_user_agent", True)),
            "resolved_user_agent": client.get("user_agent"),
            "selector_found": bool(result["selector_found"]),
            "selector_wait_attempted": bool(result["selector_wait_attempted"]),
            "persistent_context": bool(session_ctx.session_key),
            "launch_args": [],
            "warmup_performed": warmup_performed,
            "warmup_error": warmup_error,
            "challenge_detected": bool(result["challenge_detected"]),
            "challenge_clearance_seen": bool(result["challenge_clearance_seen"]),
            "challenge_resolved": bool(result["challenge_resolved"]),
        }

    def _effective_config(
        self,
        *,
        session_key: str | None,
        backend_config: dict[str, Any],
        runtime_ctx: dict[str, Any] | None,
        extra_headers: dict[str, str] | None,
    ) -> tuple[dict[str, Any], dict[str, str], list[str]]:
        cfg, merged_headers, strategies = apply_internal_stealth_defaults(
            self.name,
            session_key,
            backend_config,
            extra_headers,
        )
        runtime_ctx = runtime_ctx or {}
        explicit_user_agent = str(runtime_ctx.get("browser_user_agent") or self.base_ctx.get("browser_user_agent") or "").strip()
        use_network_user_agent = runtime_ctx.get("browser_use_network_user_agent", cfg.get("use_network_user_agent"))
        if use_network_user_agent is None:
            use_network_user_agent = True
        cfg["use_network_user_agent"] = _coerce_bool(use_network_user_agent, default=True)
        if explicit_user_agent:
            cfg["user_agent"] = explicit_user_agent
        elif cfg["use_network_user_agent"]:
            user_agent = str(runtime_ctx.get("network_user_agent") or self.base_ctx.get("network_user_agent") or "").strip()
            if user_agent:
                cfg["user_agent"] = user_agent
        locale = str(runtime_ctx.get("network_locale") or self.base_ctx.get("network_locale") or "").strip()
        if locale:
            cfg["locale"] = locale
        timezone_id = str(runtime_ctx.get("network_timezone_id") or self.base_ctx.get("network_timezone_id") or "").strip()
        if timezone_id:
            cfg["timezone_id"] = timezone_id

        cfg["headless"] = _coerce_bool(runtime_ctx.get("browser_headless", cfg.get("headless")), default=True)
        cfg["use_subprocess"] = _coerce_bool(cfg.get("use_subprocess"), default=True)
        cfg["no_sandbox"] = _coerce_bool(cfg.get("no_sandbox"), default=True)
        cfg["poll_interval_ms"] = _coerce_int(cfg.get("poll_interval_ms"), default=250, minimum=50)
        cfg["challenge_wait_ms"] = _coerce_int(
            (backend_config or {}).get("challenge_wait_ms") or cfg.get("challenge_wait_ms"),
            default=20_000,
            minimum=1_000,
        )
        cfg["version_main"] = _coerce_int(cfg.get("version_main"), default=0, minimum=0) or None
        cfg["proxy"] = str(runtime_ctx.get("network_proxy_url") or self.base_ctx.get("network_proxy_url") or cfg.get("proxy") or "").strip() or None
        width = runtime_ctx.get("browser_viewport_width", self.base_ctx.get("browser_viewport_width"))
        height = runtime_ctx.get("browser_viewport_height", self.base_ctx.get("browser_viewport_height"))
        cfg["viewport"] = {
            "width": max(320, int(width or 1920)),
            "height": max(320, int(height or 1080)),
        }
        cfg["browser_executable_path"] = str(
            cfg.get("browser_executable_path")
            or runtime_ctx.get("browser_executable_path")
            or self.base_ctx.get("browser_executable_path")
            or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        ).strip()
        cfg["driver_executable_path"] = str(cfg.get("driver_executable_path") or "").strip() or None
        return cfg, merged_headers, strategies

    @staticmethod
    def _build_options(uc: Any, cfg: dict[str, Any], merged_headers: dict[str, str]) -> tuple[Any, str | None]:
        options = uc.ChromeOptions()
        viewport = dict(cfg.get("viewport") or {})
        window_arg = f"--window-size={int(viewport.get('width') or 1920)},{int(viewport.get('height') or 1080)}"
        default_args = [
            "--no-sandbox",
            window_arg,
            "--disable-search-engine-choice-screen",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--no-zygote",
            "--ignore-certificate-errors",
            "--ignore-ssl-errors",
        ]
        seen: set[str] = set()
        for arg in default_args:
            options.add_argument(arg)
            seen.add(arg)

        accept_language = str(merged_headers.get("Accept-Language") or "").strip()
        if accept_language:
            options.add_argument(f"--accept-lang={accept_language}")
        locale = str(cfg.get("locale") or "").strip()
        if locale:
            options.add_argument(f"--lang={locale}")
        user_agent = str(cfg.get("user_agent") or "").strip()
        if user_agent:
            options.add_argument(f"--user-agent={user_agent}")
        proxy_dir: str | None = None
        proxy = _normalize_proxy(cfg.get("proxy"))
        if proxy and proxy.get("username") and proxy.get("password"):
            proxy_dir = _create_proxy_extension(proxy)
            for arg in (
                "--disable-features=DisableLoadExtensionCommandLineSwitch",
                f"--load-extension={proxy_dir}",
            ):
                if arg not in seen:
                    options.add_argument(arg)
                    seen.add(arg)
        elif proxy and proxy.get("url"):
            arg = f"--proxy-server={proxy['url']}"
            if arg not in seen:
                options.add_argument(arg)
                seen.add(arg)

        user_data_dir = str(cfg.get("user_data_dir") or "").strip()
        if user_data_dir:
            arg = f"--user-data-dir={user_data_dir}"
            if arg not in seen:
                options.add_argument(arg)
                seen.add(arg)
        return options, proxy_dir

    @classmethod
    def _launch_driver(cls, *, cfg: dict[str, Any], merged_headers: dict[str, str]) -> tuple[dict[str, Any], Any]:
        try:
            import undetected_chromedriver as uc
        except ImportError as exc:
            raise ImportError(
                "undetected-chromedriver is required for FlareSolverr-style stealth mode. Install `selenium` and `undetected-chromedriver` first."
            ) from exc

        options, proxy_extension_dir = cls._build_options(uc, cfg, merged_headers)
        browser_executable_path = str(cfg.get("browser_executable_path") or "").strip() or None
        if browser_executable_path and not Path(browser_executable_path).exists():
            browser_executable_path = None
        driver = uc.Chrome(
            options=options,
            user_data_dir=cfg.get("user_data_dir"),
            browser_executable_path=browser_executable_path,
            driver_executable_path=cfg.get("driver_executable_path"),
            version_main=cfg.get("version_main"),
            headless=bool(cfg.get("headless", True)),
            use_subprocess=bool(cfg.get("use_subprocess", False)),
            no_sandbox=bool(cfg.get("no_sandbox", True)),
        )
        try:
            driver.set_window_size(1920, 1080)
        except Exception as exc:
            suppress(site="web_access/uc_backend:set_window_size", exc=exc, fallback=None)

        async def close() -> None:
            try:
                await asyncio.to_thread(driver.quit)
            finally:
                if proxy_extension_dir:
                    shutil.rmtree(proxy_extension_dir, ignore_errors=True)

        return {
            "driver": driver,
            "stealth_config": dict(cfg),
            "cookies": [],
            "storage_state": None,
            "user_agent": cfg.get("user_agent"),
            "proxy_extension_dir": proxy_extension_dir,
        }, close

    @staticmethod
    def _selector_exists(driver: Any, selector: str) -> bool:
        try:
            return bool(
                driver.execute_script(
                    "return !!document.querySelector(arguments[0]);",
                    selector,
                )
            )
        except TypeError:
            try:
                return bool(driver.execute_script(f"return !!document.querySelector({selector!r});"))
            except Exception:
                return selector in str(getattr(driver, "page_source", "") or "")
        except Exception:
            return selector in str(getattr(driver, "page_source", "") or "")

    def _host_has_clearance(self, cookies: list[dict[str, Any]], url: str) -> bool:
        host = self._host_from_url(url)
        for cookie in cookies:
            if str(cookie.get("name") or "").strip().lower() != "cf_clearance":
                continue
            if self._host_matches(str(cookie.get("domain") or ""), host):
                return True
        return False

    def _poll_page_state(self, driver: Any, *, request: PageRequest, cfg: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        timeout_ms = max(int(timeout_ms or 0), 1_000)
        deadline = time.monotonic() + max(timeout_ms / 1000.0, 1.0)
        poll_s = max(int(cfg.get("poll_interval_ms", 250)) / 1000.0, 0.05)

        last_html = ""
        last_text = ""
        last_title = ""
        last_url = request.url
        last_cookies: list[dict[str, Any]] = []
        challenge_detected = False
        selector_found = False
        selector_wait_attempted = bool(request.wait_selector)

        while True:
            try:
                last_html = str(getattr(driver, "page_source", "") or "")
            except Exception:
                last_html = ""
            try:
                last_text = str(driver.execute_script("return document.body ? document.body.innerText : '';") or "")
            except Exception:
                last_text = ""
            try:
                last_title = str(getattr(driver, "title", "") or "")
            except Exception:
                last_title = ""
            try:
                last_url = str(getattr(driver, "current_url", request.url) or request.url)
            except Exception:
                last_url = request.url
            try:
                raw_cookies = driver.get_cookies()
                last_cookies = list(raw_cookies) if isinstance(raw_cookies, list) else []
            except Exception:
                last_cookies = []

            challenge_now = self._looks_like_challenge_payload(
                html=last_html,
                text=last_text,
                title=last_title,
            )
            challenge_detected = challenge_detected or challenge_now
            clearance_seen = self._host_has_clearance(last_cookies, last_url or request.url)
            if request.wait_selector:
                selector_found = self._selector_exists(driver, request.wait_selector)
            challenge_resolved = clearance_seen and (selector_found or not challenge_now)
            if (selector_found or not request.wait_selector) and (clearance_seen or not challenge_now):
                return {
                    "html": last_html,
                    "text": last_text,
                    "title": last_title,
                    "final_url": last_url,
                    "cookies": last_cookies,
                    "challenge_detected": challenge_detected,
                    "challenge_clearance_seen": clearance_seen,
                    "challenge_resolved": challenge_resolved,
                    "selector_found": selector_found,
                    "selector_wait_attempted": selector_wait_attempted,
                    "status": 200,
                }
            if time.monotonic() >= deadline:
                return {
                    "html": last_html,
                    "text": last_text,
                    "title": last_title,
                    "final_url": last_url,
                    "cookies": last_cookies,
                    "challenge_detected": challenge_detected,
                    "challenge_clearance_seen": clearance_seen,
                    "challenge_resolved": challenge_resolved,
                    "selector_found": selector_found,
                    "selector_wait_attempted": selector_wait_attempted,
                    "status": 403 if challenge_now and not clearance_seen else 200,
                }
            time.sleep(poll_s)

    @staticmethod
    def _navigate(driver: Any, url: str) -> None:
        driver.get(url)

    async def run(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> StealthRunResult:
        backend_config = self._build_backend_config(request, session_ctx, policy, self.name)
        runtime_ctx = self._ensure_runtime_ctx(session_ctx)

        cfg, merged_headers, strategies = self._effective_config(
            session_key=session_ctx.session_key,
            backend_config=backend_config,
            runtime_ctx=runtime_ctx,
            extra_headers=request.extra_headers or None,
        )

        client, cfg = await self._ensure_driver_client(
            session_ctx=session_ctx,
            cfg=cfg,
            merged_headers=merged_headers,
        )
        self._sync_session_state(session_ctx, cfg, client)

        driver = client["driver"]

        warmup_performed = False
        warmup_error: str | None = None
        if bool(cfg.get("warmup_enabled")) and not bool(client.get("warmup_done")):
            warmup_url = self._resolve_warmup_url(request, cfg)
            if warmup_url:
                try:
                    await asyncio.to_thread(self._navigate, driver, warmup_url)
                    warmup_performed = True
                except Exception as exc:
                    warmup_error = type(exc).__name__
            client["warmup_done"] = True

        try:
            await asyncio.to_thread(self._navigate, driver, request.url)
            result = await asyncio.to_thread(
                self._poll_page_state,
                driver,
                request=request,
                cfg=cfg,
                timeout_ms=int(request.timeout_ms or policy.timeout_ms or cfg.get("challenge_wait_ms") or 20_000),
            )
            try:
                user_agent = await asyncio.to_thread(driver.execute_script, "return navigator.userAgent;")
            except Exception:
                user_agent = cfg.get("user_agent")
        except Exception as exc:
            shot = artifact_path("screenshot", self.name, session_ctx.session_key)
            if shot:
                try:
                    await asyncio.to_thread(driver.save_screenshot, shot)
                except Exception:
                    shot = None
            detail = f"; screenshot={shot}" if shot else ""
            raise RuntimeError(f"UC navigation failed{detail}") from exc

        client["cookies"] = list(result["cookies"])
        client["user_agent"] = str(user_agent or "") or client.get("user_agent")
        self._sync_session_state(session_ctx, cfg, client)
        return StealthRunResult(
            final_url=str(result["final_url"] or request.url),
            status=int(result["status"]) if result.get("status") is not None else None,
            html=str(result["html"] or ""),
            text=str(result["text"] or ""),
            title=str(result["title"] or ""),
            transport_ok=int(result["status"] or 0) < 400 if result.get("status") is not None else True,
            raw=client,
            metadata=self._build_run_metadata(
                cfg=cfg,
                strategies=strategies,
                session_ctx=session_ctx,
                result=result,
                warmup_performed=warmup_performed,
                warmup_error=warmup_error,
                client=client,
            ),
        )

    async def preheat(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> bool:
        client = session_ctx.client if isinstance(session_ctx.client, dict) else None
        driver = client.get("driver") if isinstance(client, dict) else None
        if driver is None:
            return False
        backend_config = {
            **dict(policy.stealth_configs.get(self.name, {})),
            **dict(session_ctx.state.get("stealth_profile") or {}),
            **dict(request.runtime_hints or {}),
        }
        runtime_ctx = session_ctx.state.get("runtime_ctx")
        cfg, _, _ = self._effective_config(
            session_key=session_ctx.session_key,
            backend_config=backend_config,
            runtime_ctx=runtime_ctx if isinstance(runtime_ctx, dict) else None,
            extra_headers=request.extra_headers or None,
        )
        warmup_url = self._resolve_warmup_url(request, cfg)
        if not warmup_url:
            return False
        await asyncio.to_thread(self._navigate, driver, warmup_url)
        return True
