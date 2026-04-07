from __future__ import annotations

import sys
import types
from importlib import import_module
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
async def test_cloakbrowser_backend_navigation_helpers_delegate_to_owner() -> None:
    backend = build_stealth_backend("cloakbrowser")
    page = _AdultGatePage()
    request = PageRequest(source="x1080x", url="https://example.com/forum", purpose="list")
    policy = AccessPolicy(name="x1080x", primary_mode="http", allow_stealth_fallback=True, timeout_ms=1500)
    challenge_state = types.SimpleNamespace(challenge_detected=False, challenge_resolved=True)
    calls: list[tuple[str, object]] = []

    async def _navigate_page(**kwargs):
        calls.append(("navigate_page", kwargs["page"]))
        return "delegated-navigation", "delegated-timeout"

    async def _maybe_handle_adult_gate(**kwargs):
        calls.append(("maybe_handle_adult_gate", kwargs["page"]))
        return "adult-html", "adult-text", "adult-title", True, True, "#adult"

    async def _wait_for_selector_if_needed(**kwargs):
        calls.append(("wait_for_selector_if_needed", kwargs["page"]))
        return True, "delegated-error", True

    backend._navigation_owner = types.SimpleNamespace(
        navigate_page=_navigate_page,
        maybe_handle_adult_gate=_maybe_handle_adult_gate,
        wait_for_selector_if_needed=_wait_for_selector_if_needed,
    )

    assert await backend._navigate_page(page=page, request=request, policy=policy, cfg={}) == (
        "delegated-navigation",
        "delegated-timeout",
    )
    assert await backend._maybe_handle_adult_gate(
        page=page,
        request=request,
        policy=policy,
        html="<html></html>",
        text="adult text",
        title="adult title",
    ) == ("adult-html", "adult-text", "adult-title", True, True, "#adult")
    assert await backend._wait_for_selector_if_needed(
        page=page,
        request=request,
        policy=policy,
        challenge_state=challenge_state,
    ) == (True, "delegated-error", True)
    assert [name for name, _ in calls] == [
        "navigate_page",
        "maybe_handle_adult_gate",
        "wait_for_selector_if_needed",
    ]


@pytest.mark.asyncio
async def test_cloakbrowser_backend_post_navigation_settle_and_payload_delegate_to_owner() -> None:
    backend = build_stealth_backend("cloakbrowser")
    page = _AdultGatePage()
    request = PageRequest(source="x1080x", url="https://example.com/forum", purpose="list")
    policy = AccessPolicy(name="x1080x", primary_mode="http", allow_stealth_fallback=True, timeout_ms=1500)
    calls: list[tuple[str, object]] = []

    async def _settle_and_read_page(**kwargs):
        calls.append(("settle_and_read_page", kwargs["page"]))
        return "final-html", "final-text", "final-title"

    backend._navigation_owner = types.SimpleNamespace(settle_and_read_page=_settle_and_read_page)

    assert await backend._settle_and_read_page(page=page, request=request, policy=policy, cfg={"settle_delay_ms": 300}) == (
        "final-html",
        "final-text",
        "final-title",
    )
    assert calls == [("settle_and_read_page", page)]


@pytest.mark.asyncio
async def test_cloakbrowser_backend_challenge_helpers_delegate_to_owner() -> None:
    backend = build_stealth_backend("cloakbrowser")
    page = _AdultGatePage()
    request = PageRequest(source="x1080x", url="https://example.com/forum", purpose="list")
    policy = AccessPolicy(name="x1080x", primary_mode="http", allow_stealth_fallback=True, timeout_ms=1500)
    state = types.SimpleNamespace(challenge_detected=True, challenge_resolved=False)
    calls: list[tuple[str, object]] = []

    async def _resolve_challenge(**kwargs):
        calls.append(("resolve_challenge", kwargs["page"]))
        return "challenge-html", "challenge-text", "challenge-title", state

    def _build_challenge_trace(page_obj):
        calls.append(("build_challenge_trace", page_obj))
        return {"trace": "delegated"}

    def _challenge_state_name(state_obj):
        calls.append(("challenge_state_name", state_obj))
        return "delegated-state"

    backend._challenge_owner = types.SimpleNamespace(
        resolve_challenge=_resolve_challenge,
        build_challenge_trace=_build_challenge_trace,
        challenge_state_name=_challenge_state_name,
    )

    assert backend._build_challenge_trace(page) == {"trace": "delegated"}
    assert await backend._resolve_challenge(
        page=page,
        context=_AdultGateContext(),
        request=request,
        policy=policy,
        cfg={},
    ) == ("challenge-html", "challenge-text", "challenge-title", state)
    assert backend._challenge_state_name(state) == "delegated-state"
    assert [name for name, _ in calls] == [
        "build_challenge_trace",
        "resolve_challenge",
        "challenge_state_name",
    ]


@pytest.mark.asyncio
async def test_cloakbrowser_backend_session_runtime_helpers_delegate_to_owner() -> None:
    backend = build_stealth_backend("cloakbrowser")
    context = _AdultGateContext()
    page = context.page
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")
    client = {"cookies": [], "storage_state": None, "user_agent": None}
    calls: list[tuple[str, object]] = []

    async def _capture_context_state(**kwargs):
        calls.append(("capture_context_state", kwargs["context"]))
        return [{"name": "session", "value": "delegated"}], {"origins": ["delegated"]}, "UA/delegated"

    def _sync_client_snapshot(**kwargs):
        calls.append(("sync_client_snapshot", kwargs["client"]))
        kwargs["client"]["cookies"] = [{"name": "session", "value": "delegated"}]
        kwargs["client"]["storage_state"] = {"origins": ["delegated"]}
        kwargs["client"]["user_agent"] = "UA/delegated"
        kwargs["session_ctx"].state["storage_state"] = {"origins": ["delegated"]}
        kwargs["session_ctx"].state["user_agent"] = "UA/delegated"

    backend._session_runtime_owner = types.SimpleNamespace(
        capture_context_state=_capture_context_state,
        sync_client_snapshot=_sync_client_snapshot,
    )

    assert await backend._capture_context_state(context=context, page=page) == (
        [{"name": "session", "value": "delegated"}],
        {"origins": ["delegated"]},
        "UA/delegated",
    )
    backend._sync_client_snapshot(
        client=client,
        session_ctx=session_ctx,
        cookies=[],
        storage_state=None,
        user_agent=None,
    )
    assert client["cookies"] == [{"name": "session", "value": "delegated"}]
    assert client["storage_state"] == {"origins": ["delegated"]}
    assert client["user_agent"] == "UA/delegated"
    assert session_ctx.state["storage_state"] == {"origins": ["delegated"]}
    assert session_ctx.state["user_agent"] == "UA/delegated"
    assert [name for name, _ in calls] == [
        "capture_context_state",
        "sync_client_snapshot",
    ]


def test_cloakbrowser_backend_apply_client_config_prefers_live_client_session_config() -> None:
    backend = build_stealth_backend("cloakbrowser")
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")
    cfg = {
        "user_data_dir": "/tmp/stale-profile",
        "locale": "zh-CN",
        "timezone_id": "UTC",
        "proxy": "http://stale-proxy",
        "user_agent": "UA/stale",
    }
    client = {
        "stealth_config": {
            "user_data_dir": "/tmp/live-profile",
            "locale": "en-US",
            "timezone_id": "Asia/Shanghai",
            "proxy": "http://live-proxy",
            "user_agent": "UA/live",
        },
        "internal_strategies": ["live-strategy"],
    }

    merged_cfg, strategies = backend._apply_client_config(
        session_ctx=session_ctx,
        client=client,
        cfg=cfg,
        strategies=["fallback-strategy"],
    )

    assert merged_cfg["user_data_dir"] == "/tmp/live-profile"
    assert merged_cfg["locale"] == "en-US"
    assert merged_cfg["timezone_id"] == "Asia/Shanghai"
    assert merged_cfg["proxy"] == "http://live-proxy"
    assert merged_cfg["user_agent"] == "UA/live"
    assert strategies == ["live-strategy"]
    assert session_ctx.state["profile_dir"] == "/tmp/live-profile"
    assert session_ctx.state["locale"] == "en-US"
    assert session_ctx.state["timezone"] == "Asia/Shanghai"
    assert session_ctx.state["proxy"] == "http://live-proxy"
    assert session_ctx.state["user_agent"] == "UA/live"


def test_cloakbrowser_backend_apply_client_config_keeps_request_scoped_values_for_reused_session() -> None:
    backend = build_stealth_backend("cloakbrowser")
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")
    cfg = {
        "user_data_dir": "/tmp/request-profile",
        "locale": "zh-CN",
        "timezone_id": "UTC",
        "proxy": "http://request-proxy",
        "user_agent": "UA/request",
        "wait_until": "networkidle",
        "network_idle": True,
        "settle_delay_ms": 450,
        "post_challenge_wait_ms": 900,
        "challenge_wait_ms": 2200,
    }
    client = {
        "stealth_config": {
            "user_data_dir": "/tmp/live-profile",
            "locale": "en-US",
            "timezone_id": "Asia/Shanghai",
            "proxy": "http://live-proxy",
            "user_agent": "UA/live",
            "wait_until": "domcontentloaded",
            "network_idle": False,
            "settle_delay_ms": 50,
            "post_challenge_wait_ms": 0,
            "challenge_wait_ms": 6000,
        },
        "internal_strategies": ["live-strategy"],
    }

    merged_cfg, strategies = backend._apply_client_config(
        session_ctx=session_ctx,
        client=client,
        cfg=cfg,
        strategies=["fallback-strategy"],
    )

    assert merged_cfg["user_data_dir"] == "/tmp/live-profile"
    assert merged_cfg["locale"] == "en-US"
    assert merged_cfg["timezone_id"] == "Asia/Shanghai"
    assert merged_cfg["proxy"] == "http://live-proxy"
    assert merged_cfg["user_agent"] == "UA/live"
    assert merged_cfg["wait_until"] == "networkidle"
    assert merged_cfg["network_idle"] is True
    assert merged_cfg["settle_delay_ms"] == 450
    assert merged_cfg["post_challenge_wait_ms"] == 900
    assert merged_cfg["challenge_wait_ms"] == 2200
    assert strategies == ["live-strategy"]
    assert session_ctx.state["profile_dir"] == "/tmp/live-profile"
    assert session_ctx.state["locale"] == "en-US"
    assert session_ctx.state["timezone"] == "Asia/Shanghai"
    assert session_ctx.state["proxy"] == "http://live-proxy"
    assert session_ctx.state["user_agent"] == "UA/live"


@pytest.mark.asyncio
async def test_cloakbrowser_backend_preheat_delegates_to_session_runtime_owner() -> None:
    backend = build_stealth_backend("cloakbrowser")
    context = _AdultGateContext()
    session_ctx = SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser")
    session_ctx.client = {"context": context}
    calls: list[tuple[str, object]] = []

    async def _preheat_context(**kwargs):
        calls.append(("preheat_context", kwargs["context"]))
        return True

    backend._session_runtime_owner = types.SimpleNamespace(
        preheat_context=_preheat_context,
        build_backend_config=lambda **kwargs: {},
        effective_config=lambda **kwargs: types.SimpleNamespace(values={"warmup_url": "https://example.com/home"}),
        resolve_warmup_url=lambda request, cfg: cfg.get("warmup_url"),
    )

    result = await backend.preheat(
        request=PageRequest(source="x1080x", url="https://example.com/forum", purpose="list"),
        session_ctx=session_ctx,
        policy=AccessPolicy(name="x1080x", primary_mode="http", allow_stealth_fallback=True, timeout_ms=1500),
    )

    assert result is True
    assert calls == [("preheat_context", context)]


def test_cloak_support_does_not_export_owner_specific_helpers() -> None:
    support = import_module("web_access.executors.stealth_backends.cloak_support")

    assert not hasattr(support, "append_recent")
    assert not hasattr(support, "call_with_supported_kwargs")
    assert not hasattr(support, "coerce_bool")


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
async def test_cloak_navigation_owner_degrades_playwright_timeout_for_network_idle_wait() -> None:
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError

    from web_access.executors.stealth_backends.cloak_navigation import CloakNavigationOwner

    class _PlaywrightTimeoutPage(_AdultGatePage):
        async def goto(self, url, timeout=None, wait_until=None, referer=None) -> None:
            self.url = url
            self.goto_calls.append((url, timeout, wait_until, referer))

        async def wait_for_load_state(self, state, timeout=None) -> None:
            self.wait_calls.append((state, timeout))
            if state == "networkidle":
                raise PlaywrightTimeoutError("network never idles")

    owner = CloakNavigationOwner()
    page = _PlaywrightTimeoutPage()

    attempted, timed_out = await owner.navigate_page(
        page=page,
        request=PageRequest(source="x1080x", url="https://example.com/forum", purpose="list"),
        policy=AccessPolicy(name="x1080x", primary_mode="http", allow_stealth_fallback=True, timeout_ms=1500),
        cfg={"wait_until": "domcontentloaded", "network_idle": True},
    )

    assert attempted is True
    assert timed_out is True


@pytest.mark.asyncio
async def test_cloak_navigation_owner_records_playwright_timeout_for_wait_selector() -> None:
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError

    from web_access.executors.stealth_backends.cloak_navigation import CloakNavigationOwner

    class _PlaywrightSelectorTimeoutPage(_AdultGatePage):
        async def wait_for_selector(self, selector, timeout=None) -> None:
            self.wait_calls.append((selector, timeout))
            raise PlaywrightTimeoutError(selector)

    owner = CloakNavigationOwner()
    page = _PlaywrightSelectorTimeoutPage()

    found, wait_error, attempted = await owner.wait_for_selector_if_needed(
        page=page,
        request=PageRequest(source="x1080x", url="https://example.com/forum", purpose="list", wait_selector="#threadlist"),
        policy=AccessPolicy(name="x1080x", primary_mode="http", allow_stealth_fallback=True, timeout_ms=1500),
        challenge_state=types.SimpleNamespace(challenge_detected=False, challenge_resolved=True),
    )

    assert found is False
    assert wait_error == "TimeoutError"
    assert attempted is True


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


@pytest.mark.asyncio
async def test_cloakbrowser_backend_marks_timeout_navigation_as_navigation_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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

    async def _timeout(*args, **kwargs):
        del args, kwargs
        raise TimeoutError("network never idles")

    monkeypatch.setattr(backend, "_navigate_page", _timeout)

    with pytest.raises(RuntimeError, match="CloakBrowser navigation failed") as excinfo:
        await backend.run(
            request=PageRequest(source="x1080x", url="https://example.com/forum", purpose="list"),
            session_ctx=SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser"),
            policy=AccessPolicy(name="x1080x", primary_mode="http", allow_stealth_fallback=True, timeout_ms=1500),
        )

    exc = excinfo.value
    assert isinstance(exc.__cause__, TimeoutError)
    assert getattr(exc, "error_code", None) == "navigation_failed"
    assert getattr(exc, "metadata", {}).get("error_code") == "navigation_failed"
    assert getattr(exc, "metadata", {}).get("failure_stage") == "navigation"
    assert getattr(exc, "metadata", {}).get("failure_reason") == "TimeoutError"


@pytest.mark.asyncio
async def test_cloakbrowser_backend_marks_playwright_timeout_navigation_as_navigation_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError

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

    async def _timeout(*args, **kwargs):
        del args, kwargs
        raise PlaywrightTimeoutError("network never idles")

    monkeypatch.setattr(backend, "_navigate_page", _timeout)

    with pytest.raises(RuntimeError, match="CloakBrowser navigation failed") as excinfo:
        await backend.run(
            request=PageRequest(source="x1080x", url="https://example.com/forum", purpose="list"),
            session_ctx=SessionContext(session_key="x1080x:list:example.com", mode="stealth", backend_name="cloakbrowser"),
            policy=AccessPolicy(name="x1080x", primary_mode="http", allow_stealth_fallback=True, timeout_ms=1500),
        )

    exc = excinfo.value
    assert isinstance(exc.__cause__, PlaywrightTimeoutError)
    assert getattr(exc, "error_code", None) == "navigation_failed"
    assert getattr(exc, "metadata", {}).get("error_code") == "navigation_failed"
    assert getattr(exc, "metadata", {}).get("failure_stage") == "navigation"
    assert getattr(exc, "metadata", {}).get("failure_reason") == "TimeoutError"
