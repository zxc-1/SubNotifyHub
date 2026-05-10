from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from web_access.constants import HTTP_MODE, PAGE_STATE_CF_HARD_CHALLENGE, PAGE_STATE_CHALLENGE, PAGE_STATE_SUCCESS, STEALTH_MODE
from web_access.gateway import PageGateway
from web_access.models import AccessPolicy, PageRequest, PageSnapshot


class _FakePolicyResolver:
    def __init__(self, policy: AccessPolicy) -> None:
        self._policy = policy

    def resolve_policy(self, request: PageRequest) -> AccessPolicy:
        return self._policy

    def resolve_runtime_hints(self, request: PageRequest, policy: AccessPolicy) -> dict[str, object]:
        del policy
        return dict(request.runtime_hints)

    def resolve_stealth_backend(self, request: PageRequest, policy: AccessPolicy) -> str:
        del request, policy
        return "cloakbrowser"

    def resolve_cache_ttl(self, policy: AccessPolicy, *, snapshot_state: str) -> int:
        del policy, snapshot_state
        return 0

    def list_domain_rules(self) -> list[dict[str, object]]:
        return []


class _FakeOrderedBackendPolicyResolver(_FakePolicyResolver):
    def __init__(self, policy: AccessPolicy, backends: tuple[str, ...]) -> None:
        super().__init__(policy)
        self._backends = backends

    def resolve_stealth_backend(self, request: PageRequest, policy: AccessPolicy) -> str:
        del request, policy
        return self._backends[0]

    def resolve_stealth_backends(self, request: PageRequest, policy: AccessPolicy) -> tuple[str, ...]:
        del request, policy
        return self._backends


class _FakeExecutorManager:
    def __init__(self, snapshots_by_mode: dict[str, list[PageSnapshot]]) -> None:
        self.snapshots_by_mode = {key: list(value) for key, value in snapshots_by_mode.items()}
        self.calls: list[dict[str, object]] = []

    async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
        del policy
        self.calls.append({"mode": mode, "url": request.url, "reused": session_ctx.reused, "session_key": session_ctx.session_key})
        try:
            return self.snapshots_by_mode[mode].pop(0)
        except (KeyError, IndexError) as exc:
            raise AssertionError(f"unexpected mode call: {mode}") from exc


class _FakeExecutorManagerWithCookieClient(_FakeExecutorManager):
    async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
        session_ctx.client = {
            "cookies": [{"name": "cf_clearance", "value": "ok", "domain": ".agaghhh.cc"}],
            "user_agent": "UA/1.0",
            "storage_state": {"origins": []},
        }
        return await super().run(mode, request, session_ctx, policy)


class _FakeExecutorManagerWithPreheat(_FakeExecutorManager):
    def __init__(self, snapshots_by_mode: dict[str, list[PageSnapshot]]) -> None:
        super().__init__(snapshots_by_mode)
        self.preheat_calls: list[dict[str, object]] = []

    async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
        session_ctx.client = {"context": object()}
        return await super().run(mode, request, session_ctx, policy)

    async def preheat(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> bool:  # type: ignore[no-untyped-def]
        del policy
        self.preheat_calls.append(
            {
                "mode": mode,
                "url": request.url,
                "session_key": session_ctx.session_key,
            }
        )
        return True


class _BackendFallbackExecutorManager:
    def __init__(self, responses: dict[str, object]) -> None:
        self.responses = dict(responses)
        self.calls: list[dict[str, object]] = []

    async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
        del policy
        backend = str(request.stealth_backend or "")
        self.calls.append(
            {
                "mode": mode,
                "backend": backend,
                "session_key": session_ctx.session_key,
                "reused": session_ctx.reused,
            }
        )
        response = self.responses[backend]
        if isinstance(response, Exception):
            raise response
        return response


def _policy(*, primary_mode: str, allow_stealth_fallback: bool = True) -> AccessPolicy:
    return AccessPolicy(
        name="x1080x-protected",
        primary_mode=primary_mode,
        allow_stealth_fallback=allow_stealth_fallback,
        timeout_ms=15000,
        use_session=True,
        session_required=False,
        cache_ttl_sec=0,
        cache_failure_ttl_sec=0,
        stealth_backend="cloakbrowser",
        allowed_stealth_backends=("cloakbrowser",),
    )


def _x1080x_list_success_html() -> str:
    return (
        "<html><body><table id='threadlisttableid'>"
        "<tbody id='normalthread_100'><tr><td>"
        "<a class='s xst' href='forum.php?mod=viewthread&tid=100'>thread-ok</a>"
        "</td></tr></tbody></table>" + ("thread-ok " * 80) + "</body></html>"
    )


def _x1080x_detail_success_html() -> str:
    return (
        "<html><body><span id='thread_subject'>OK</span>"
        "<td id='postmessage_100' class='t_f'>"
        "magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678"
        "</td></body></html>"
    )


def test_gateway_build_mode_chain_only_emits_http_and_stealth() -> None:
    policy = _policy(primary_mode=HTTP_MODE, allow_stealth_fallback=True)
    chain = list(PageGateway._build_mode_chain(PageRequest(source="x1080x", url="https://agaghhh.cc", purpose="list"), policy))

    assert chain == [HTTP_MODE, STEALTH_MODE]


@pytest.mark.asyncio
async def test_gateway_falls_back_from_http_to_stealth_and_records_metrics() -> None:
    challenge = PageSnapshot(
        ok=False,
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        mode=HTTP_MODE,
        status=403,
        html="<html><title>Just a moment...</title><body>challenge</body></html>",
        text="Just a moment...",
        title="Just a moment...",
        metadata={"transport_ok": False},
        errors=[],
        page_state=PAGE_STATE_CHALLENGE,
    )
    success_html = _x1080x_list_success_html()
    success = PageSnapshot(
        ok=True,
        url=challenge.url,
        final_url=challenge.final_url,
        mode=STEALTH_MODE,
        status=200,
        html=success_html,
        text=("thread-ok " * 80),
        title="OK",
        metadata={"transport_ok": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE)),
        executor_manager=_FakeExecutorManager({HTTP_MODE: [challenge], STEALTH_MODE: [success]}),
    )

    snapshot = await gateway.open(
        PageRequest(
            source="x1080x",
            url=challenge.url,
            purpose="list",
            session_key="x1080x:list",
            wait_selector="body",
        )
    )

    assert snapshot.ok is True
    assert snapshot.mode == STEALTH_MODE
    metrics = gateway.list_metrics()
    assert metrics["totals"]["total"] == 1
    assert metrics["totals"]["success_rate"] == 1.0
    assert metrics["totals"]["fallback_depth"] == 1.0


@pytest.mark.asyncio
async def test_gateway_reuses_session_for_same_session_key() -> None:
    success_html = _x1080x_detail_success_html()
    success = PageSnapshot(
        ok=True,
        url="https://agaghhh.cc/forum.php?mod=viewthread&tid=100&page=1",
        final_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=100&page=1",
        mode=STEALTH_MODE,
        status=200,
        html=success_html,
        text="OK magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678",
        title="OK",
        metadata={"transport_ok": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    executor = _FakeExecutorManager({STEALTH_MODE: [success, replace(success)]})
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=STEALTH_MODE, allow_stealth_fallback=False)),
        executor_manager=executor,
    )
    request = PageRequest(
        source="x1080x",
        url=success.url,
        purpose="detail",
        session_key="x1080x:detail",
        wait_selector="body",
    )

    first = await gateway.open(request)
    second = await gateway.open(request)

    assert first.ok is True
    assert second.ok is True
    assert executor.calls[0]["reused"] is False
    assert executor.calls[1]["reused"] is True
    metrics = gateway.list_metrics()
    assert metrics["totals"]["session_reuse_count"] == 1


@pytest.mark.asyncio
async def test_gateway_keeps_stealth_session_when_http_challenge_repeats_before_fallback() -> None:
    challenge = PageSnapshot(
        ok=False,
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        mode=HTTP_MODE,
        status=403,
        html="<html><title>Just a moment...</title><body>challenge</body></html>",
        text="Just a moment...",
        title="Just a moment...",
        metadata={"transport_ok": False},
        errors=[],
        page_state=PAGE_STATE_CHALLENGE,
    )
    success = PageSnapshot(
        ok=True,
        url=challenge.url,
        final_url=challenge.final_url,
        mode=STEALTH_MODE,
        status=200,
        html="<html><body><div id='threadlist'>ok</div></body></html>",
        text="ok",
        title="Forum",
        metadata={
            "transport_ok": True,
            "challenge_detected": True,
            "challenge_clearance_seen": True,
            "challenge_resolved": True,
        },
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    second_success = PageSnapshot(
        ok=True,
        url=challenge.url,
        final_url=challenge.final_url,
        mode=STEALTH_MODE,
        status=200,
        html=_x1080x_list_success_html(),
        text=("thread-ok " * 80),
        title="OK",
        metadata={"transport_ok": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    executor = _FakeExecutorManager({HTTP_MODE: [challenge, replace(challenge)], STEALTH_MODE: [success, second_success]})
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE)),
        executor_manager=executor,
    )
    request = PageRequest(
        source="x1080x",
        url=challenge.url,
        purpose="list",
        session_key="x1080x:reuse-after-http-challenge",
        wait_selector="body",
    )

    first = await gateway.open(request)
    second = await gateway.open(request)

    assert first.ok is True
    assert second.ok is True
    assert [call["mode"] for call in executor.calls] == [HTTP_MODE, STEALTH_MODE, HTTP_MODE, STEALTH_MODE]
    assert executor.calls[1]["reused"] is False
    assert executor.calls[3]["reused"] is True


@pytest.mark.asyncio
async def test_gateway_keeps_session_when_login_page_follows_clearance_resolution() -> None:
    login = PageSnapshot(
        ok=False,
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        final_url="https://agaghhh.cc/member.php?mod=logging&action=login",
        mode=STEALTH_MODE,
        status=200,
        html="<html><body><form><input type='password'></form></body></html>",
        text="请先登录",
        title="登录",
        metadata={
            "transport_ok": True,
            "challenge_detected": True,
            "challenge_clearance_seen": True,
            "challenge_resolved": False,
        },
        errors=[],
        page_state="login",
    )
    executor = _FakeExecutorManagerWithCookieClient({STEALTH_MODE: [login, replace(login)]})
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=STEALTH_MODE, allow_stealth_fallback=False)),
        executor_manager=executor,
    )
    request = PageRequest(
        source="x1080x",
        url=login.url,
        purpose="list",
        session_key="x1080x:clearance",
    )

    first = await gateway.open(request)
    bundle = gateway.export_cookie_bundle("x1080x:clearance", backend_name="cloakbrowser")
    await gateway.open(request)

    assert first.page_state == "login"
    assert bundle is not None
    assert bundle["cookies"][0]["name"] == "cf_clearance"
    assert executor.calls[0]["reused"] is False
    assert executor.calls[1]["reused"] is True


@pytest.mark.asyncio
async def test_gateway_invalidates_login_session_without_clearance_signal() -> None:
    login = PageSnapshot(
        ok=False,
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        final_url="https://agaghhh.cc/member.php?mod=logging&action=login",
        mode=STEALTH_MODE,
        status=200,
        html="<html><body><form><input type='password'></form></body></html>",
        text="请先登录",
        title="登录",
        metadata={
            "transport_ok": True,
            "challenge_detected": True,
            "challenge_clearance_seen": False,
            "challenge_resolved": False,
        },
        errors=[],
        page_state="login",
    )
    executor = _FakeExecutorManagerWithCookieClient({STEALTH_MODE: [login, replace(login)]})
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=STEALTH_MODE, allow_stealth_fallback=False)),
        executor_manager=executor,
    )
    request = PageRequest(
        source="x1080x",
        url=login.url,
        purpose="list",
        session_key="x1080x:no-clearance",
    )

    first = await gateway.open(request)
    bundle = gateway.export_cookie_bundle("x1080x:no-clearance", backend_name="cloakbrowser")
    await gateway.open(request)

    assert first.page_state == "login"
    assert bundle is None
    assert executor.calls[0]["reused"] is False
    assert executor.calls[1]["reused"] is False


@pytest.mark.asyncio
async def test_gateway_short_circuits_on_cf_hard_challenge_without_stealth_fallback() -> None:
    challenge = PageSnapshot(
        ok=False,
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        mode=HTTP_MODE,
        status=403,
        html="",
        text="",
        title="Just a moment...",
        metadata={"transport_ok": False, "cf_mitigated": "challenge"},
        errors=[],
        page_state=PAGE_STATE_CHALLENGE,
    )
    executor = _FakeExecutorManager({HTTP_MODE: [challenge]})
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE)),
        executor_manager=executor,
    )

    snapshot = await gateway.open(
        PageRequest(
            source="x1080x",
            url=challenge.url,
            purpose="list",
            session_key="x1080x:hard",
        )
    )

    assert snapshot.ok is False
    assert snapshot.page_state == PAGE_STATE_CF_HARD_CHALLENGE
    assert [call["mode"] for call in executor.calls] == [HTTP_MODE]
    metrics = gateway.list_metrics()
    assert metrics["totals"]["challenge_rate"] == 1.0
    assert metrics["totals"]["failure_reason_top"][0]["reason"] == PAGE_STATE_CF_HARD_CHALLENGE


@pytest.mark.asyncio
async def test_gateway_keeps_cloak_challenge_semantics_when_backend_returns_blocked_snapshot() -> None:
    blocked = PageSnapshot(
        ok=False,
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        mode=STEALTH_MODE,
        status=403,
        html="<html><title>Just a moment...</title><body><div id='challenge-spinner'></div></body></html>",
        text="Just a moment... Verify you are human Cloudflare",
        title="Just a moment...",
        metadata={
            "transport_ok": False,
            "stealth_backend": "cloakbrowser",
            "challenge_detected": True,
            "challenge_resolved": False,
            "challenge_clearance_seen": False,
            "cf_mitigated": "challenge",
        },
        errors=[],
    )
    executor = _FakeExecutorManager({STEALTH_MODE: [blocked]})
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=STEALTH_MODE, allow_stealth_fallback=False)),
        executor_manager=executor,
    )

    snapshot = await gateway.open(
        PageRequest(
            source="x1080x",
            url=blocked.url,
            purpose="list",
            session_key="x1080x:cloak-challenge",
        )
    )

    assert snapshot.ok is False
    assert snapshot.page_state == PAGE_STATE_CF_HARD_CHALLENGE
    assert snapshot.metadata["challenge_seen_in_chain"] is True
    assert snapshot.metadata["failure_reasons_in_chain"] == [PAGE_STATE_CF_HARD_CHALLENGE]
    assert [call["reused"] for call in executor.calls] == [False]


@pytest.mark.asyncio
async def test_gateway_schedules_periodic_preheat_without_blocking_request() -> None:
    success = PageSnapshot(
        ok=True,
        url="https://agaghhh.cc/forum.php?mod=viewthread&tid=100&page=1",
        final_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=100&page=1",
        mode=STEALTH_MODE,
        status=200,
        html=_x1080x_detail_success_html(),
        text="OK magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678",
        title="OK",
        metadata={"transport_ok": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    executor = _FakeExecutorManagerWithPreheat({STEALTH_MODE: [success]})
    gateway = PageGateway(
        base_ctx={
            "network_timeout_s": 25,
            "web_access_preheat_enabled": True,
            "web_access_preheat_interval_s": 0,
        },
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=STEALTH_MODE, allow_stealth_fallback=False)),
        executor_manager=executor,
    )

    snapshot = await gateway.open(
        PageRequest(
            source="x1080x",
            url=success.url,
            purpose="detail",
            session_key="x1080x:preheat",
        )
    )
    await asyncio.sleep(0)

    assert snapshot.ok is True
    assert executor.preheat_calls
    assert executor.preheat_calls[0]["session_key"] == "x1080x:preheat"
    sessions = gateway.list_sessions()
    assert sessions[0]["last_preheat_status"] == "done"


@pytest.mark.asyncio
async def test_gateway_metrics_report_challenge_rate_and_session_refresh_count() -> None:
    challenge = PageSnapshot(
        ok=False,
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        mode=HTTP_MODE,
        status=403,
        html="<html><body>challenge</body></html>",
        text="challenge",
        title="Just a moment...",
        metadata={"transport_ok": False},
        errors=[],
        page_state=PAGE_STATE_CHALLENGE,
    )
    success = PageSnapshot(
        ok=True,
        url=challenge.url,
        final_url=challenge.final_url,
        mode=STEALTH_MODE,
        status=200,
        html=_x1080x_list_success_html(),
        text=("thread-ok " * 80),
        title="OK",
        metadata={"transport_ok": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    second_success = PageSnapshot(
        ok=True,
        url=challenge.url,
        final_url=challenge.final_url,
        mode=STEALTH_MODE,
        status=200,
        html=_x1080x_list_success_html(),
        text=("thread-ok " * 80),
        title="OK",
        metadata={"transport_ok": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    executor = _FakeExecutorManager({HTTP_MODE: [challenge, replace(challenge)], STEALTH_MODE: [success, second_success]})
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE)),
        executor_manager=executor,
    )
    base_request = PageRequest(
        source="x1080x",
        url=challenge.url,
        purpose="list",
        session_key="x1080x:metrics",
    )

    await gateway.open(base_request)
    await gateway.open(replace(base_request, force_mode=STEALTH_MODE, metadata={"force_profile_fingerprint": "rotated-profile"}))

    metrics = gateway.list_metrics()

    assert metrics["totals"]["challenge_rate"] == 0.5
    assert metrics["totals"]["session_refresh_count"] == 1
    assert metrics["totals"]["max_attempt"] == 2
    assert metrics["totals"]["failure_reason_top"][0]["reason"] == PAGE_STATE_CHALLENGE


@pytest.mark.asyncio
async def test_gateway_falls_back_to_next_stealth_backend_after_executor_error() -> None:
    success_html = "<html><body><div id='threadlist'>" + ("thread-ok " * 80) + "</div></body></html>"
    success = PageSnapshot(
        ok=True,
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        mode=STEALTH_MODE,
        status=200,
        html=success_html,
        text=("thread-ok " * 80),
        title="Forum",
        metadata={"transport_ok": True, "selector_found": True, "selector_wait_attempted": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    executor = _BackendFallbackExecutorManager(
        {
            "undetected_chromedriver": RuntimeError("UC navigation failed"),
            "cloakbrowser": success,
        }
    )
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakeOrderedBackendPolicyResolver(
            _policy(primary_mode=STEALTH_MODE, allow_stealth_fallback=False),
            ("undetected_chromedriver", "cloakbrowser"),
        ),
        executor_manager=executor,
    )

    snapshot = await gateway.open(
        PageRequest(
            source="x1080x",
            url=success.url,
            purpose="list",
            session_key="x1080x:backend-fallback",
            wait_selector="body",
        )
    )

    assert snapshot.ok is True
    assert [call["backend"] for call in executor.calls] == ["undetected_chromedriver", "cloakbrowser"]


@pytest.mark.asyncio
async def test_gateway_retries_next_stealth_backend_after_partial_render() -> None:
    partial = PageSnapshot(
        ok=False,
        url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        final_url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        mode=STEALTH_MODE,
        status=200,
        html="<html><body>safe gate</body></html>",
        text="满18岁，请点此进入",
        title="SEHUATANG.ORG",
        metadata={"transport_ok": True, "selector_wait_attempted": True, "selector_found": False},
        errors=[],
        page_state="partial_render",
    )
    success = PageSnapshot(
        ok=True,
        url=partial.url,
        final_url=partial.final_url,
        mode=STEALTH_MODE,
        status=200,
        html="<html><body><table><tbody id='normalthread_1'></tbody></table>" + ("thread list " * 80) + "</body></html>",
        text=("thread list " * 80),
        title="Forum",
        metadata={"transport_ok": True, "selector_wait_attempted": True, "selector_found": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    executor = _BackendFallbackExecutorManager(
        {
            "cloakbrowser": partial,
            "undetected_chromedriver": success,
        }
    )
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakeOrderedBackendPolicyResolver(
            _policy(primary_mode=STEALTH_MODE, allow_stealth_fallback=False),
            ("cloakbrowser", "undetected_chromedriver"),
        ),
        executor_manager=executor,
    )

    snapshot = await gateway.open(
        PageRequest(
            source="sehuatang",
            url=partial.url,
            purpose="list",
            session_key="sehuatang:backend-fallback",
            wait_selector="tbody[id^='normalthread_']",
        )
    )

    assert snapshot.ok is True
    assert snapshot.page_state == PAGE_STATE_SUCCESS
    assert [call["backend"] for call in executor.calls] == ["cloakbrowser", "undetected_chromedriver"]
