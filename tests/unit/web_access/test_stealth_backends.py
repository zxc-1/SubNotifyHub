from __future__ import annotations

import shutil
import sys
import types
from pathlib import Path

import pytest

from web_access.executors.stealth_backends import build_stealth_backend
from web_access.executors.stealth_backends.cloak_challenge_state import CloakChallengeOwner
from web_access.executors.stealth_backends.uc_backend import _create_proxy_extension
from web_access.models import AccessPolicy, PageRequest
from web_access.sessions import SessionContext


def test_cloak_backend_removed_from_broad_exception_baseline() -> None:
    baseline = Path("tools/baselines/broad_exception_paths.txt").read_text(encoding="utf-8").splitlines()
    assert "web_access/executors/stealth_backends/cloak_backend.py::run" not in baseline


def test_clearance_cookie_domain_only_matches_same_host_or_subdomain() -> None:
    assert CloakChallengeOwner.host_matches(".example.com", "example.com") is True
    assert CloakChallengeOwner.host_matches(".example.com", "sub.example.com") is True
    assert CloakChallengeOwner.host_matches("sub.example.com", "example.com") is False


def test_uc_proxy_extension_escapes_proxy_credentials() -> None:
    proxy_dir = _create_proxy_extension(
        {
            "url": "http://proxy.example:8080",
            "username": 'user"; chrome.runtime.reload();//',
            "password": "pa\\ss'word",
        }
    )
    try:
        background = (Path(proxy_dir) / "background.js").read_text(encoding="utf-8")
    finally:
        shutil.rmtree(proxy_dir, ignore_errors=True)

    assert 'username: "user\\"; chrome.runtime.reload();//"' in background
    assert 'password: "pa\\\\ss\\u0027word"' not in background
    assert 'password: "pa\\\\ss\'word"' in background


class _FakeLocator:
    async def inner_text(self, timeout=None):
        return "hello"


class _ChallengeLocator:
    def __init__(self, page, selector: str) -> None:
        self.page = page
        self.selector = selector

    async def inner_text(self, timeout=None):
        del timeout
        return self.page.current_text

    async def count(self):
        return 1 if self.page.selector_visible(self.selector) else 0

    async def click(self, timeout=None):
        del timeout
        self.page.clicks.append(self.selector)
        self.page.on_verify_click(self.selector)
        return None

    async def get_attribute(self, name: str):
        return self.page.get_attribute(self.selector, name)


class _FakeKeyboard:
    def __init__(self, page) -> None:
        self.page = page

    async def press(self, key: str):
        self.page.key_presses.append(key)
        if key == "Space":
            self.page.on_verify_click("keyboard:space")
        return None


class _FakePage:
    def __init__(self) -> None:
        self.url = "https://example.com"
        self.goto_calls: list[tuple[object, ...]] = []
        self.wait_calls: list[tuple[object, ...]] = []
        self.closed = False
        self.reload_calls: list[tuple[object, ...]] = []
        self.clicks: list[str] = []
        self.key_presses: list[str] = []
        self.evaluate_calls: list[str] = []
        self.keyboard = _FakeKeyboard(self)
        self.current_html = "<html><body>hello</body></html>"
        self.current_text = "hello"
        self.current_title = "Hello"
        self._event_handlers: dict[str, list] = {}
        self.turnstile_token = ""
        self.frames: list[object] = []

    async def goto(self, url, timeout=None, wait_until=None, referer=None):
        self.url = url
        self.goto_calls.append((url, timeout, wait_until, referer))

    async def wait_for_load_state(self, state, timeout=None):
        self.wait_calls.append((state, timeout))

    async def wait_for_selector(self, selector, timeout=None):
        self.wait_calls.append((selector, timeout))
        if not self.selector_visible(selector):
            raise TimeoutError(f"missing selector: {selector}")

    async def wait_for_timeout(self, timeout):
        self.wait_calls.append(("timeout", timeout))

    async def content(self):
        return self.current_html

    def locator(self, selector):
        return _ChallengeLocator(self, selector)

    async def title(self):
        return self.current_title

    async def evaluate(self, script):
        self.evaluate_calls.append(script)
        if "navigator.userAgent" in script:
            return "UA/1.0"
        return None

    async def reload(self, wait_until=None, timeout=None):
        self.reload_calls.append((wait_until, timeout))
        return None

    async def close(self):
        self.closed = True
        return None

    def on(self, event: str, callback):
        self._event_handlers.setdefault(event, []).append(callback)
        return None

    def emit(self, event: str, payload):
        for callback in self._event_handlers.get(event, []):
            callback(payload)

    def selector_visible(self, selector: str) -> bool:
        if selector == "body":
            return True
        if selector == "input[name='cf-turnstile-response']":
            return "cf-turnstile-response" in self.current_html
        return selector in self.current_html

    def on_verify_click(self, _source: str) -> None:
        return None

    def get_attribute(self, selector: str, name: str):
        if selector == "input[name='cf-turnstile-response']" and name == "value":
            return self.turnstile_token
        return None


class _FakeContext:
    def __init__(self, pages=None) -> None:
        self._pages = list(pages or [_FakePage()])
        self.created_pages: list[_FakePage] = []
        self.headers = None
        self.closed = False
        self.init_scripts: list[str] = []

    async def new_page(self):
        page = self._pages.pop(0) if self._pages else _FakePage()
        self.created_pages.append(page)
        return page

    async def set_extra_http_headers(self, headers):
        self.headers = headers

    async def cookies(self):
        return [{"name": "cf_clearance", "value": "abc"}]

    async def storage_state(self):
        return {"origins": []}

    async def add_init_script(self, script):
        self.init_scripts.append(script)
        return None

    async def close(self):
        self.closed = True
        return None


class _FakeBrowser:
    def __init__(self, pages=None) -> None:
        self.context = _FakeContext(pages=pages)

    async def new_context(self, **_kwargs):
        return self.context

    async def close(self):
        return None


def _fake_launch(headless=True, **_kwargs):
    del headless
    return _FakeBrowser()


class _FakeBrowserTypeLauncher:
    def __init__(self, *, context: _FakeContext | None = None) -> None:
        self.context = context or _FakeContext()
        self.launch_calls: list[dict[str, object]] = []
        self.persistent_calls: list[dict[str, object]] = []

    async def launch_persistent_context(self, user_data_dir, **kwargs):
        self.persistent_calls.append({"user_data_dir": str(user_data_dir), **kwargs})
        return self.context

    async def launch(self, **kwargs):
        self.launch_calls.append(dict(kwargs))
        return _FakeBrowser()


class _TimeoutPage(_FakePage):
    async def wait_for_load_state(self, state, timeout=None):
        self.wait_calls.append((state, timeout))
        raise TimeoutError("network never idles")

    async def wait_for_selector(self, selector, timeout=None):
        self.wait_calls.append((selector, timeout))
        raise TimeoutError("selector missing")


class _ChallengeContext(_FakeContext):
    def __init__(self, pages=None) -> None:
        super().__init__(pages=pages)
        self.cookie_jar: list[dict[str, str]] = []

    async def cookies(self):
        return list(self.cookie_jar)


class _ChallengePage(_FakePage):
    def __init__(self, context: _ChallengeContext, *, resolve_after_click: bool) -> None:
        super().__init__()
        self.context = context
        self.resolve_after_click = resolve_after_click
        self.challenge_checks = 0
        self._resolved = False
        self.current_html = (
            "<html><head><title>Just a moment...</title></head>"
            "<body><div id='challenge-spinner'></div><div id='turnstile-wrapper'></div>"
            "<input name='cf-turnstile-response' value=''></body></html>"
        )
        self.current_text = "Just a moment... Verify you are human Cloudflare"
        self.current_title = "Just a moment..."

    async def wait_for_load_state(self, state, timeout=None):
        self.wait_calls.append((state, timeout))
        return None

    async def wait_for_selector(self, selector, timeout=None):
        self.wait_calls.append((selector, timeout))
        if selector == "#threadlist" and not self._resolved:
            raise TimeoutError("selector missing")
        return None

    async def content(self):
        self.challenge_checks += 1
        return self.current_html

    async def reload(self, wait_until=None, timeout=None):
        self.reload_calls.append((wait_until, timeout))
        if self.resolve_after_click and any(cookie.get("name") == "cf_clearance" for cookie in self.context.cookie_jar):
            self._resolved = True
            self.current_html = "<html><body><div id='threadlist'>ok</div></body></html>"
            self.current_text = "thread list ok"
            self.current_title = "Forum"
        return None

    def on_verify_click(self, _source: str) -> None:
        if not self.resolve_after_click:
            return None
        self.turnstile_token = "token-ok"
        self.context.cookie_jar = [{"name": "cf_clearance", "value": "ok", "domain": ".example.com"}]
        return None


class _FrameChallengePage(_ChallengePage):
    def __init__(self, context: _ChallengeContext, *, pat_console: bool = False) -> None:
        super().__init__(context, resolve_after_click=True)
        self.page_verify_visible = False
        self.frames = [_FakeFrame(self)]
        self.pat_console = pat_console

    async def goto(self, url, timeout=None, wait_until=None):
        await super().goto(url, timeout=timeout, wait_until=wait_until)
        self.emit(
            "response",
            _FakeResponse(
                "https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/g/pat/abc",
                401,
                {"server": "cloudflare", "cf-ray": "pat-ray"},
            ),
        )
        if self.pat_console:
            self.emit("console", _FakeConsoleMessage("startGroupCollapsed", "Request for the Private Access Token challenge."))
            self.emit("console", _FakeConsoleMessage("error", "Failed to load resource: the server responded with a status of 401 ()"))


class _ReloadAbortChallengePage(_ChallengePage):
    async def reload(self, wait_until=None, timeout=None):
        self.reload_calls.append((wait_until, timeout))
        if self.resolve_after_click and any(cookie.get("name") == "cf_clearance" for cookie in self.context.cookie_jar):
            self._resolved = True
            self.current_html = "<html><body><div id='threadlist'>ok</div></body></html>"
            self.current_text = "thread list ok"
            self.current_title = "Forum"
            raise RuntimeError("Page.reload: net::ERR_ABORTED; maybe frame was detached?")
        return None

    def selector_visible(self, selector: str) -> bool:
        if selector in {"#turnstile-wrapper", "iframe[src*='turnstile']"}:
            return self.page_verify_visible
        return super().selector_visible(selector)


class _FakeFrame:
    def __init__(self, page: _ChallengePage) -> None:
        self.page = page
        self.clicks: list[str] = []
        self.url = "https://challenges.cloudflare.com/turnstile/frame"

    def locator(self, selector: str):
        return _FakeFrameLocator(self, selector)


class _FakeFrameLocator:
    def __init__(self, frame: _FakeFrame, selector: str) -> None:
        self.frame = frame
        self.selector = selector

    async def count(self):
        return 1 if self.selector in {"#turnstile", "input[type='checkbox']", "label.ctp-checkbox-label"} else 0

    async def click(self, timeout=None):
        del timeout
        self.frame.clicks.append(self.selector)
        self.frame.page.clicks.append(f"frame:{self.selector}")
        self.frame.page.on_verify_click(f"frame:{self.selector}")
        return None

    async def get_attribute(self, name: str):
        return None


class _FakeResponse:
    def __init__(self, url: str, status: int, headers: dict[str, str] | None = None) -> None:
        self.url = url
        self.status = status
        self.headers = headers or {}


class _FakeConsoleMessage:
    def __init__(self, type_: str, text: str) -> None:
        self.type = type_
        self.text = text


def test_build_stealth_backend_defaults_to_undetected_chromedriver(monkeypatch) -> None:
    monkeypatch.setitem(
        sys.modules,
        "undetected_chromedriver",
        types.SimpleNamespace(ChromeOptions=object, Chrome=object),
    )

    backend = build_stealth_backend()
    assert backend.name == "undetected_chromedriver"


def test_build_stealth_backend_supports_undetected_chromedriver(monkeypatch) -> None:
    monkeypatch.setitem(
        sys.modules,
        "undetected_chromedriver",
        types.SimpleNamespace(ChromeOptions=object, Chrome=object),
    )

    backend = build_stealth_backend("undetected_chromedriver")
    assert backend.name == "undetected_chromedriver"


class _FakeUCChromeOptions:
    def __init__(self) -> None:
        self.arguments: list[str] = []

    def add_argument(self, arg: str) -> None:
        self.arguments.append(arg)


class _FakeUCDriver:
    instances: list["_FakeUCDriver"] = []

    def __init__(
        self,
        *,
        options,
        browser_executable_path=None,
        driver_executable_path=None,
        version_main=None,
        headless=False,
        user_data_dir=None,
        use_subprocess=True,
        no_sandbox=True,
        **kwargs,
    ) -> None:
        self.options = options
        self.browser_executable_path = browser_executable_path
        self.driver_executable_path = driver_executable_path
        self.version_main = version_main
        self.headless = headless
        self.user_data_dir = user_data_dir
        self.use_subprocess = use_subprocess
        self.no_sandbox = no_sandbox
        self.extra_kwargs = dict(kwargs)
        self.page_source = "<html><body><div id='threadlist'>ok</div></body></html>"
        self.current_url = "https://example.com/forum"
        self.title = "Forum"
        self._cookies = [{"name": "cf_clearance", "value": "ok", "domain": ".example.com"}]
        self.user_agent = "UA/1.0"
        self.get_calls: list[str] = []
        self.script_calls: list[str] = []
        self.window_sizes: list[tuple[int, int]] = []
        self.quit_called = False
        _FakeUCDriver.instances.append(self)

    def get(self, url: str) -> None:
        self.current_url = url
        self.get_calls.append(url)

    def set_window_size(self, width: int, height: int) -> None:
        self.window_sizes.append((width, height))

    def execute_script(self, script: str, *args):
        self.script_calls.append(script)
        if "navigator.userAgent" in script:
            return self.user_agent
        if "document.readyState" in script:
            return "complete"
        if "document.body ? document.body.innerText" in script:
            return "thread list ok"
        if "document.querySelector(arguments[0])" in script:
            selector = args[0] if args else ""
            return selector == "#threadlist"
        return None

    def get_cookies(self):
        return list(self._cookies)

    def quit(self) -> None:
        self.quit_called = True


@pytest.mark.asyncio
async def test_uc_backend_uses_persistent_driver_and_reuses_session(monkeypatch) -> None:
    _FakeUCDriver.instances.clear()
    monkeypatch.setitem(
        sys.modules,
        "undetected_chromedriver",
        types.SimpleNamespace(ChromeOptions=_FakeUCChromeOptions, Chrome=_FakeUCDriver),
    )

    backend = build_stealth_backend("undetected_chromedriver")
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_backend="undetected_chromedriver",
        allowed_stealth_backends=("undetected_chromedriver",),
        stealth_configs={"undetected_chromedriver": {"headless": True, "use_subprocess": True}},
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        wait_selector="#threadlist",
    )
    session_ctx = SessionContext(
        session_key="x1080x:list:example.com",
        mode="stealth",
        backend_name="undetected_chromedriver",
    )

    first = await backend.run(request=request, session_ctx=session_ctx, policy=policy)
    second = await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert len(_FakeUCDriver.instances) == 1
    driver = _FakeUCDriver.instances[0]
    assert "--no-sandbox" in driver.options.arguments
    assert any(arg.startswith("--user-data-dir=") for arg in driver.options.arguments)
    assert driver.user_data_dir == session_ctx.state["profile_dir"]
    assert driver.use_subprocess is True
    assert first.metadata["engine"] == "undetected_chromedriver"
    assert second.metadata["engine"] == "undetected_chromedriver"
    assert session_ctx.client["cookies"][0]["name"] == "cf_clearance"
    assert session_ctx.client["user_agent"] == "UA/1.0"


@pytest.mark.asyncio
async def test_cloakbrowser_backend_uses_async_persistent_context_and_reuses_session(monkeypatch) -> None:
    launch_calls: list[dict[str, object]] = []

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        launch_calls.append({"user_data_dir": str(user_data_dir), **kwargs})
        return _FakeContext()

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={"cloakbrowser": {"network_idle": True, "persistent_context": True}},
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        wait_selector="body",
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    first = await backend.run(request=request, session_ctx=session_ctx, policy=policy)
    second = await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert len(launch_calls) == 1
    assert launch_calls[0]["headless"] is True
    assert launch_calls[0]["locale"] is not None
    assert "cloakbrowser" in str(launch_calls[0]["user_data_dir"])
    assert session_ctx.state["profile_dir"] == str(launch_calls[0]["user_data_dir"])
    assert first.metadata["engine"] == "cloakbrowser"
    assert second.metadata["engine"] == "cloakbrowser"
    assert session_ctx.client["cookies"][0]["name"] == "cf_clearance"
    assert session_ctx.client["storage_state"] == {"origins": []}
    assert session_ctx.client["user_agent"] == "UA/1.0"


@pytest.mark.asyncio
async def test_cloakbrowser_backend_filters_global_extra_headers_for_challenge_compatibility(monkeypatch) -> None:
    context = _FakeContext()

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        del user_data_dir, kwargs
        return context

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={"cloakbrowser": {"persistent_context": True}},
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        extra_headers={"X-Test": "1"},
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert context.headers == {"Accept-Language": context.headers["Accept-Language"]}


@pytest.mark.asyncio
async def test_cloakbrowser_backend_can_skip_network_user_agent_and_keep_native_browser_ua(monkeypatch) -> None:
    launch_calls: list[dict[str, object]] = []

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        launch_calls.append({"user_data_dir": str(user_data_dir), **kwargs})
        return _FakeContext()

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser", base_ctx={"network_user_agent": "UA/stale"})
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={"cloakbrowser": {"persistent_context": True, "use_network_user_agent": False}},
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        wait_selector="body",
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert "user_agent" not in launch_calls[0]
    assert session_ctx.client["user_agent"] == "UA/1.0"


@pytest.mark.asyncio
async def test_cloakbrowser_backend_passes_referer_on_navigation(monkeypatch) -> None:
    context = _FakeContext()

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        del user_data_dir, kwargs
        return context

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={"cloakbrowser": {"persistent_context": True}},
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        referer="https://example.com/forum.php",
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    page = context.created_pages[-1]
    assert page.goto_calls[0][3] == "https://example.com/forum.php"


@pytest.mark.asyncio
async def test_cloakbrowser_backend_can_warmup_and_disable_http2_on_first_profile_boot(monkeypatch) -> None:
    launch_calls: list[dict[str, object]] = []
    context = _FakeContext(pages=[_FakePage(), _TimeoutPage()])

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        launch_calls.append({"user_data_dir": str(user_data_dir), **kwargs})
        return context

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={
            "cloakbrowser": {
                "network_idle": True,
                "persistent_context": True,
                "warmup_enabled": True,
                "warmup_url": "https://example.com/home",
                "disable_http2_on_first_run": True,
            }
        },
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        wait_selector="#threadlist",
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    result = await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert result.html == "<html><body>hello</body></html>"
    assert launch_calls[0]["args"] == ["--disable-http2"]
    visited = [call[0] for page in context.created_pages for call in page.goto_calls]
    assert visited[:2] == ["https://example.com/home", "https://example.com/forum"]
    assert result.metadata["warmup_performed"] is True
    assert result.metadata["selector_found"] is False
    assert result.metadata["selector_wait_error"] == "TimeoutError"
    assert result.metadata["network_idle_wait_attempted"] is True
    assert result.metadata["network_idle_wait_timed_out"] is True


@pytest.mark.asyncio
async def test_cloakbrowser_backend_resolves_challenge_via_verify_click_and_clearance_reload(monkeypatch) -> None:
    context = _ChallengeContext()
    page = _ChallengePage(context, resolve_after_click=True)
    context._pages = [page]

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        del user_data_dir, kwargs
        return context

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={"cloakbrowser": {"persistent_context": True}},
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        wait_selector="#threadlist",
        runtime_hints={"challenge_wait_ms": 1500},
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    result = await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert result.title == "Forum"
    assert result.html == "<html><body><div id='threadlist'>ok</div></body></html>"
    assert result.metadata["challenge_detected"] is True
    assert result.metadata["challenge_resolved"] is True
    assert result.metadata["challenge_clearance_seen"] is True
    assert result.metadata["challenge_reload_attempted"] is True
    assert result.metadata["challenge_click_attempts"] >= 1
    assert result.metadata["selector_found"] is True
    assert context.cookie_jar[0]["name"] == "cf_clearance"


@pytest.mark.asyncio
async def test_cloakbrowser_backend_returns_challenge_snapshot_when_resolution_exhausted(monkeypatch) -> None:
    context = _ChallengeContext()
    context.cookie_jar = [{"name": "session", "value": "persist", "domain": ".example.com"}]
    page = _ChallengePage(context, resolve_after_click=False)
    context._pages = [page]

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        del user_data_dir, kwargs
        return context

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={"cloakbrowser": {"persistent_context": True}},
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        runtime_hints={"challenge_wait_ms": 1500},
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    result = await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert result.status == 403
    assert result.transport_ok is False
    assert result.title == "Just a moment..."
    assert "challenge-spinner" in str(result.html)
    assert "Verify you are human" in str(result.text)
    assert result.metadata["challenge_detected"] is True
    assert result.metadata["challenge_resolved"] is False
    assert result.metadata["challenge_clearance_seen"] is False
    assert result.metadata["challenge_click_attempts"] >= 1
    assert result.metadata["challenge_reload_attempted"] is False
    assert session_ctx.client["cookies"] == [{"name": "session", "value": "persist", "domain": ".example.com"}]
    assert session_ctx.client["storage_state"] == {"origins": []}
    assert session_ctx.client["user_agent"] == "UA/1.0"
    assert session_ctx.state["storage_state"] == {"origins": []}
    assert session_ctx.state["user_agent"] == "UA/1.0"


@pytest.mark.asyncio
async def test_cloakbrowser_backend_extracts_turnstile_token_and_uses_frame_click(monkeypatch) -> None:
    context = _ChallengeContext()
    page = _FrameChallengePage(context)
    context._pages = [page]

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        del user_data_dir, kwargs
        return context

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={"cloakbrowser": {"persistent_context": True}},
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        wait_selector="#threadlist",
        runtime_hints={"challenge_wait_ms": 1500},
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    result = await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert result.metadata["challenge_resolved"] is True
    assert result.metadata["turnstile_token"] == "token-ok"
    assert result.metadata["turnstile_token_source"].startswith("page:")
    assert any(method.startswith("frame:") for method in result.metadata["challenge_click_methods"])
    assert page.frames[0].clicks


@pytest.mark.asyncio
async def test_cloakbrowser_backend_tolerates_reload_abort_after_clearance(monkeypatch) -> None:
    context = _ChallengeContext()
    page = _ReloadAbortChallengePage(context, resolve_after_click=True)
    context._pages = [page]

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        del user_data_dir, kwargs
        return context

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={"cloakbrowser": {"persistent_context": True}},
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        wait_selector="#threadlist",
        runtime_hints={"challenge_wait_ms": 1500},
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    result = await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert result.metadata["challenge_resolved"] is True
    assert result.metadata["challenge_clearance_seen"] is True
    assert result.metadata["challenge_reload_attempted"] is True
    assert result.metadata["selector_found"] is True
    assert result.title == "Forum"


@pytest.mark.asyncio
async def test_cloakbrowser_backend_records_pat_network_and_console_signals(monkeypatch) -> None:
    context = _ChallengeContext()
    page = _FrameChallengePage(context, pat_console=True)
    context._pages = [page]

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        del user_data_dir, kwargs
        return context

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    policy = AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={"cloakbrowser": {"persistent_context": True}},
    )
    request = PageRequest(
        source="x1080x",
        url="https://example.com/forum",
        purpose="list",
        runtime_hints={"challenge_wait_ms": 1500},
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    result = await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert result.metadata["pat_challenge_seen"] is True
    assert 401 in result.metadata["pat_statuses"]
    assert any("Private Access Token challenge" in msg for msg in result.metadata["challenge_console_messages"])
