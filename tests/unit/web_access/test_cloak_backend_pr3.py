from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from core.exceptions.base import ExternalServiceError
from web_access.executors.stealth_backends import build_stealth_backend
from web_access.models import AccessPolicy, PageRequest
from web_access.sessions import SessionContext


class _AdultGateLocator:
    def __init__(self, page: "_AdultGatePage", selector: str) -> None:
        self.page = page
        self.selector = selector

    @property
    def first(self) -> "_AdultGateLocator":
        return self

    async def count(self) -> int:
        return 1 if self.page.selector_visible(self.selector) else 0

    async def click(self, timeout=None) -> None:
        del timeout
        self.page.on_click(self.selector)

    async def inner_text(self, timeout=None) -> str:
        del timeout
        return self.page.current_text


class _AdultGatePage:
    def __init__(self) -> None:
        self.url = "https://example.com/adult"
        self.closed = False
        self.goto_calls: list[tuple[Any, ...]] = []
        self.wait_calls: list[tuple[Any, ...]] = []
        self.current_html = "<html><body><a>If you are over 18</a></body></html>"
        self.current_text = "If you are over 18"
        self.current_title = "Adult Gate"

    async def goto(self, url, timeout=None, wait_until=None, referer=None) -> None:
        self.url = url
        self.goto_calls.append((url, timeout, wait_until, referer))

    async def wait_for_load_state(self, state, timeout=None) -> None:
        self.wait_calls.append((state, timeout))

    async def wait_for_selector(self, selector, timeout=None) -> None:
        self.wait_calls.append((selector, timeout))
        if not self.selector_visible(selector):
            raise TimeoutError(selector)

    async def wait_for_timeout(self, timeout) -> None:
        self.wait_calls.append(("timeout", timeout))

    async def content(self) -> str:
        return self.current_html

    def locator(self, selector: str) -> _AdultGateLocator:
        return _AdultGateLocator(self, selector)

    async def title(self) -> str:
        return self.current_title

    async def evaluate(self, script: str):
        if "navigator.userAgent" in script:
            return "UA/1.0"
        return None

    async def close(self) -> None:
        self.closed = True

    def on(self, event: str, callback) -> None:
        del event, callback

    def selector_visible(self, selector: str) -> bool:
        if selector == "body":
            return True
        if selector == "a:has-text('If you are over 18')":
            return "If you are over 18" in self.current_html
        if selector == "#threadlist":
            return "#threadlist" in self.current_html
        return selector in self.current_html

    def on_click(self, selector: str) -> None:
        if selector == "a:has-text('If you are over 18')":
            self.current_html = "<html><body><div id='threadlist'>ok</div></body></html>"
            self.current_text = "thread list ok"
            self.current_title = "Forum"


class _AdultGateContext:
    def __init__(self) -> None:
        self.page = _AdultGatePage()
        self.headers = None

    async def new_page(self) -> _AdultGatePage:
        return self.page

    async def set_extra_http_headers(self, headers) -> None:
        self.headers = headers

    async def cookies(self):
        return []

    async def storage_state(self):
        return {"origins": []}

    async def close(self) -> None:
        return None


def test_cloakbrowser_effective_config_merges_runtime_overrides() -> None:
    backend = build_stealth_backend(
        "cloakbrowser",
        base_ctx={
            "network_user_agent": "UA/base",
            "browser_viewport_width": 1400,
            "network_timezone_id": "Asia/Shanghai",
        },
    )

    effective = backend._effective_config(
        session_key="x1080x:list:example.com",
        backend_config={"persistent_context": True},
        runtime_ctx={
            "browser_user_agent": "UA/runtime",
            "browser_viewport_height": 720,
            "network_locale": "en-US",
            "browser_headless": "false",
        },
    )

    assert effective.values["user_agent"] == "UA/runtime"
    assert effective.values["locale"] == "en-US"
    assert effective.values["timezone_id"] == "Asia/Shanghai"
    assert effective.values["viewport"]["width"] == 1400
    assert effective.values["viewport"]["height"] == 720
    assert effective.values["headless"] is False
    assert isinstance(effective.internal_strategies, list)


@pytest.mark.asyncio
async def test_cloakbrowser_backend_passes_adult_gate_and_preserves_metadata_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    context = _AdultGateContext()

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
    )
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")

    result = await backend.run(request=request, session_ctx=session_ctx, policy=policy)

    assert result.title == "Forum"
    assert result.html == "<html><body><div id='threadlist'>ok</div></body></html>"
    assert result.metadata["adult_gate_detected"] is True
    assert result.metadata["adult_gate_passed"] is True
    assert result.metadata["adult_gate_selector"] == "a:has-text('If you are over 18')"
    assert result.metadata["challenge_detected"] is False
    assert result.metadata["challenge_resolved"] is True


@pytest.mark.asyncio
async def test_cloakbrowser_backend_degrades_known_adult_gate_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    backend = build_stealth_backend("cloakbrowser")

    async def _boom(*args, **kwargs):
        del args, kwargs
        raise ExternalServiceError("adult gate verify failed")

    monkeypatch.setattr(backend, "_maybe_pass_adult_gate", _boom)

    html, text, title, detected, passed, selector = await backend._maybe_handle_adult_gate(
        page=_AdultGatePage(),
        request=PageRequest(source="x1080x", url="https://example.com/forum", purpose="list"),
        policy=AccessPolicy(name="x1080x", primary_mode="http", allow_stealth_fallback=True, timeout_ms=1500),
        html="<html><body><a>If you are over 18</a></body></html>",
        text="If you are over 18",
        title="Adult Gate",
    )

    assert html == "<html><body><a>If you are over 18</a></body></html>"
    assert text == "If you are over 18"
    assert title == "Adult Gate"
    assert detected is True
    assert passed is False
    assert selector is None


@pytest.mark.asyncio
async def test_cloakbrowser_backend_run_propagates_unexpected_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    backend = build_stealth_backend("cloakbrowser")
    context = _AdultGateContext()

    async def _fake_ensure_client_session(*, request, session_ctx, policy):
        del request, session_ctx, policy
        return {"context": context}, {}, {}, []

    async def _fake_apply_context_headers(*args, **kwargs):
        del args, kwargs
        return {}

    async def _fake_maybe_run_warmup(**kwargs):
        del kwargs
        return False, None

    monkeypatch.setattr(backend, "_ensure_client_session", _fake_ensure_client_session)
    monkeypatch.setattr(backend, "_apply_client_config", lambda **kwargs: (kwargs["cfg"], kwargs["strategies"]))
    monkeypatch.setattr(backend, "_apply_context_headers", _fake_apply_context_headers)
    monkeypatch.setattr(backend, "_maybe_run_warmup", _fake_maybe_run_warmup)

    async def _boom(*args, **kwargs):
        del args, kwargs
        raise RuntimeError("unexpected navigate bug")

    monkeypatch.setattr(backend, "_navigate_page", _boom)

    with pytest.raises(RuntimeError, match="unexpected navigate bug"):
        await backend.run(
            request=PageRequest(source="x1080x", url="https://example.com/forum", purpose="list"),
            session_ctx=SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser"),
            policy=AccessPolicy(name="x1080x", primary_mode="http", allow_stealth_fallback=True, timeout_ms=1500),
        )
