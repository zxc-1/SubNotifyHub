from __future__ import annotations

from dataclasses import replace

import pytest

from web_access.constants import PAGE_STATE_CF_HARD_CHALLENGE, PAGE_STATE_SUCCESS, STEALTH_MODE
from web_access.gateway import PageGateway
from web_access.models import AccessPolicy, PageRequest, PageSnapshot


class _FakePolicyResolver:
    def __init__(self, policy: AccessPolicy) -> None:
        self._policy = policy

    def resolve_policy(self, request: PageRequest) -> AccessPolicy:
        del request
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


class _FakeExecutorManagerWithCookieClient:
    def __init__(self, snapshots_by_mode: dict[str, list[PageSnapshot]]) -> None:
        self.snapshots_by_mode = {key: list(value) for key, value in snapshots_by_mode.items()}
        self.calls: list[dict[str, object]] = []

    async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
        del policy
        session_ctx.client = {
            "cookies": [{"name": "cf_clearance", "value": "ok", "domain": ".agaghhh.cc"}],
            "user_agent": "UA/1.0",
            "storage_state": {"origins": []},
        }
        self.calls.append({"mode": mode, "url": request.url, "reused": session_ctx.reused, "session_key": session_ctx.session_key})
        try:
            return self.snapshots_by_mode[mode].pop(0)
        except (KeyError, IndexError) as exc:
            raise AssertionError(f"unexpected mode call: {mode}") from exc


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
                "url": request.url,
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


@pytest.mark.asyncio
async def test_gateway_invalidates_unresolved_cf_hard_challenge_session_even_with_clearance_signal() -> None:
    blocked = PageSnapshot(
        ok=False,
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        mode=STEALTH_MODE,
        status=403,
        html="<html><title>Just a moment...</title><body>Verify you are human Cloudflare</body></html>",
        text="Just a moment... Verify you are human Cloudflare",
        title="Just a moment...",
        metadata={
            "transport_ok": False,
            "challenge_detected": True,
            "challenge_clearance_seen": True,
            "challenge_resolved": False,
            "cf_mitigated": "challenge",
        },
        errors=[],
    )
    executor = _FakeExecutorManagerWithCookieClient({STEALTH_MODE: [blocked, replace(blocked)]})
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=STEALTH_MODE, allow_stealth_fallback=False)),
        executor_manager=executor,
    )
    request = PageRequest(
        source="x1080x",
        url=blocked.url,
        purpose="list",
        session_key="x1080x:unresolved-clearance",
    )

    first = await gateway.open(request)
    bundle = gateway.export_cookie_bundle("x1080x:unresolved-clearance", backend_name="cloakbrowser")
    await gateway.open(request)

    assert first.page_state == PAGE_STATE_CF_HARD_CHALLENGE
    assert bundle is None
    assert executor.calls[0]["reused"] is False
    assert executor.calls[1]["reused"] is False


@pytest.mark.asyncio
async def test_gateway_retries_next_stealth_backend_after_cf_hard_challenge() -> None:
    blocked = PageSnapshot(
        ok=False,
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        mode=STEALTH_MODE,
        status=403,
        html="<html><title>Just a moment...</title><body>Verify you are human Cloudflare</body></html>",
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
    success = PageSnapshot(
        ok=True,
        url=blocked.url,
        final_url=blocked.final_url,
        mode=STEALTH_MODE,
        status=200,
        html=_x1080x_list_success_html(),
        text=("thread-ok " * 80),
        title="Forum",
        metadata={"transport_ok": True, "selector_found": True, "selector_wait_attempted": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    executor = _BackendFallbackExecutorManager(
        {
            "cloakbrowser": blocked,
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
            source="x1080x",
            url=blocked.url,
            purpose="list",
            session_key="x1080x:cf-hard-backend-fallback",
            wait_selector="tbody[id^='normalthread_']",
        )
    )

    assert snapshot.ok is True
    assert snapshot.page_state == PAGE_STATE_SUCCESS
    assert snapshot.metadata["challenge_seen_in_chain"] is True
    assert snapshot.metadata["failure_reasons_in_chain"] == [PAGE_STATE_CF_HARD_CHALLENGE]
    assert [call["backend"] for call in executor.calls] == ["cloakbrowser", "undetected_chromedriver"]


@pytest.mark.asyncio
async def test_gateway_does_not_circuit_open_stealth_backend_after_single_cf_hard_challenge() -> None:
    class _SequencedBackendExecutor:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []
            self._responses: dict[str, list[PageSnapshot]] = {
                "cloakbrowser": [
                    PageSnapshot(
                        ok=False,
                        url="https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=100",
                        final_url="https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=100",
                        mode=STEALTH_MODE,
                        status=403,
                        html="<html><title>Just a moment...</title><body>Verify you are human Cloudflare</body></html>",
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
                    ),
                    PageSnapshot(
                        ok=True,
                        url="https://agaghhh.cc/forum.php?mod=viewthread&tid=100",
                        final_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=100",
                        mode=STEALTH_MODE,
                        status=200,
                        html=_x1080x_detail_success_html(),
                        text="OK magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678",
                        title="OK",
                        metadata={"transport_ok": True, "selector_found": True, "selector_wait_attempted": True},
                        errors=[],
                        page_state=PAGE_STATE_SUCCESS,
                    ),
                ],
                "undetected_chromedriver": [
                    PageSnapshot(
                        ok=False,
                        url="https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=100",
                        final_url="https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=100",
                        mode=STEALTH_MODE,
                        status=403,
                        html="<html><title>Just a moment...</title><body>Verify you are human Cloudflare</body></html>",
                        text="Just a moment... Verify you are human Cloudflare",
                        title="Just a moment...",
                        metadata={
                            "transport_ok": False,
                            "stealth_backend": "undetected_chromedriver",
                            "challenge_detected": True,
                            "challenge_resolved": False,
                            "challenge_clearance_seen": False,
                        },
                        errors=[],
                        page_state=PAGE_STATE_CF_HARD_CHALLENGE,
                    )
                ],
            }

        async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
            del policy
            backend = str(request.stealth_backend or "")
            self.calls.append({"mode": mode, "backend": backend, "url": request.url, "reused": session_ctx.reused})
            return self._responses[backend].pop(0)

    executor = _SequencedBackendExecutor()
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakeOrderedBackendPolicyResolver(
            replace(
                _policy(primary_mode=STEALTH_MODE, allow_stealth_fallback=False),
                circuit_breaker_threshold=2,
                circuit_breaker_cooldown_sec=120,
            ),
            ("cloakbrowser", "undetected_chromedriver"),
        ),
        executor_manager=executor,
    )

    first = await gateway.open(
        PageRequest(
            source="x1080x",
            url="https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=100",
            purpose="detail",
            session_key="x1080x:single-cf-hard-not-open",
            wait_selector="body",
        )
    )
    second = await gateway.open(
        PageRequest(
            source="x1080x",
            url="https://agaghhh.cc/forum.php?mod=viewthread&tid=100",
            purpose="detail",
            session_key="x1080x:single-cf-hard-not-open",
            wait_selector="body",
        )
    )

    assert first.ok is False
    assert second.ok is True
    assert [call["backend"] for call in executor.calls] == ["cloakbrowser", "undetected_chromedriver", "cloakbrowser"]
    health = {(row["mode"], row["backend_name"]): row for row in gateway.list_health()}
    assert health[(STEALTH_MODE, "cloakbrowser")]["is_open"] is False
