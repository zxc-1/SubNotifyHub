from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from web_access.executors.stealth_backends import build_stealth_backend
from web_access.models import AccessPolicy, PageRequest
from web_access.sessions import SessionContext


class _FlowLocator:
    def __init__(self, page: "_FlowPage", selector: str) -> None:
        self.page = page
        self.selector = selector

    @property
    def first(self) -> "_FlowLocator":
        return self

    async def count(self) -> int:
        return 1 if self.page.selector_visible(self.selector) else 0

    async def click(self, timeout=None) -> None:
        del timeout
        self.page.on_verify_click(self.selector)

    async def inner_text(self, timeout=None) -> str:
        del timeout
        return self.page.current_text

    async def get_attribute(self, name: str) -> str | None:
        if self.selector == "input[name='cf-turnstile-response']" and name == "value":
            return self.page.turnstile_token
        return None


class _FlowKeyboard:
    def __init__(self, page: "_FlowPage") -> None:
        self.page = page

    async def press(self, key: str) -> None:
        if key == "Space":
            self.page.on_verify_click("keyboard:space")


class _FlowPage:
    def __init__(self, *, mode: str) -> None:
        self.mode = mode
        self.url = "https://example.com/forum"
        self.closed = False
        self.current_html = (
            "<html><head><title>Just a moment...</title></head>"
            "<body><div id='challenge-spinner'></div><div id='turnstile-wrapper'></div>"
            "<input name='cf-turnstile-response' value=''></body></html>"
        )
        self.current_text = "Just a moment... Verify you are human Cloudflare"
        self.current_title = "Just a moment..."
        self.turnstile_token = ""
        self.frames: list[object] = []
        self.keyboard = _FlowKeyboard(self)
        self._event_handlers: dict[str, list[Any]] = {}

    async def goto(self, url: str, timeout=None, wait_until=None, referer=None) -> None:
        del timeout, wait_until, referer
        self.url = url
        if self.mode == "navigation_failed":
            raise TimeoutError("network never idles")

    async def wait_for_load_state(self, state: str, timeout=None) -> None:
        del state, timeout

    async def wait_for_selector(self, selector: str, timeout=None) -> None:
        del timeout
        if not self.selector_visible(selector):
            raise TimeoutError(selector)

    async def wait_for_timeout(self, timeout: int) -> None:
        del timeout

    async def content(self) -> str:
        return self.current_html

    def locator(self, selector: str) -> _FlowLocator:
        return _FlowLocator(self, selector)

    async def title(self) -> str:
        return self.current_title

    async def evaluate(self, script: str):
        if "navigator.userAgent" in script:
            return "UA/1.0"
        return None

    async def close(self) -> None:
        self.closed = True

    def on(self, event: str, callback: Any) -> None:
        self._event_handlers.setdefault(event, []).append(callback)

    def selector_visible(self, selector: str) -> bool:
        if selector == "body":
            return True
        if selector == "input[name='cf-turnstile-response']":
            return "cf-turnstile-response" in self.current_html
        return selector in self.current_html

    def on_verify_click(self, _selector: str) -> None:
        return None


class _FlowContext:
    def __init__(self, page: _FlowPage) -> None:
        self.page = page
        self.headers = None
        self.cookie_jar = [{"name": "session", "value": "persist", "domain": ".example.com"}]

    async def new_page(self) -> _FlowPage:
        return self.page

    async def set_extra_http_headers(self, headers) -> None:
        self.headers = headers

    async def cookies(self):
        return list(self.cookie_jar)

    async def storage_state(self):
        return {"origins": []}

    async def close(self) -> None:
        return None


def _policy() -> AccessPolicy:
    return AccessPolicy(
        name="x1080x",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=1500,
        stealth_configs={"cloakbrowser": {"persistent_context": True}},
    )


def _request(**overrides: Any) -> PageRequest:
    payload: dict[str, Any] = {
        "source": "x1080x",
        "url": "https://example.com/forum",
        "purpose": "list",
    }
    payload.update(overrides)
    return PageRequest(**payload)


@pytest.mark.asyncio
async def test_cloakbrowser_flow_marks_unresolved_challenge_as_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    context = _FlowContext(_FlowPage(mode="challenge_blocked"))

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        del user_data_dir, kwargs
        return context

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    with pytest.raises(RuntimeError, match="challenge blocked") as excinfo:
        await backend.run(
            request=_request(runtime_hints={"challenge_wait_ms": 1200}),
            session_ctx=session_ctx,
            policy=_policy(),
        )

    exc = excinfo.value
    assert getattr(exc, "error_code", None) == "challenge_blocked"
    assert getattr(exc, "metadata", {}).get("challenge_detected") is True
    assert getattr(exc, "metadata", {}).get("challenge_resolved") is False
    assert getattr(exc, "metadata", {}).get("final_url") == "https://example.com/forum"
    assert getattr(exc, "metadata", {}).get("title") == "Just a moment..."
    assert "Verify you are human" in str(getattr(exc, "metadata", {}).get("text"))
    assert "challenge-spinner" in str(getattr(exc, "metadata", {}).get("html"))
    assert session_ctx.client["cookies"] == [{"name": "session", "value": "persist", "domain": ".example.com"}]
    assert session_ctx.client["storage_state"] == {"origins": []}
    assert session_ctx.client["user_agent"] == "UA/1.0"


@pytest.mark.asyncio
async def test_cloakbrowser_flow_wraps_navigation_timeout_with_error_code(monkeypatch: pytest.MonkeyPatch) -> None:
    context = _FlowContext(_FlowPage(mode="navigation_failed"))

    async def _fake_persistent_launch(user_data_dir, **kwargs):
        del user_data_dir, kwargs
        return context

    monkeypatch.setitem(
        sys.modules,
        "cloakbrowser",
        types.SimpleNamespace(launch_persistent_context_async=_fake_persistent_launch),
    )

    backend = build_stealth_backend("cloakbrowser")
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    with pytest.raises(RuntimeError, match="CloakBrowser navigation failed") as excinfo:
        await backend.run(
            request=_request(),
            session_ctx=session_ctx,
            policy=_policy(),
        )

    exc = excinfo.value
    assert isinstance(exc.__cause__, TimeoutError)
    assert getattr(exc, "error_code", None) == "navigation_failed"
    assert getattr(exc, "metadata", {}).get("error_code") == "navigation_failed"
    assert getattr(exc, "metadata", {}).get("failure_stage") == "navigation"
    assert getattr(exc, "metadata", {}).get("failure_reason") == "TimeoutError"
    assert getattr(exc, "metadata", {}).get("challenge_state") == "not_checked"
    assert getattr(exc, "metadata", {}).get("navigation_state") == "failed"
