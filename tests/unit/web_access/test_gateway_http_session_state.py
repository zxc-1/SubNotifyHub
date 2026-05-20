from __future__ import annotations

import pytest

from tests.unit.web_access.test_gateway import _FakePolicyResolver, _policy, _x1080x_detail_success_html
from web_access.constants import HTTP_MODE, PAGE_STATE_CHALLENGE, PAGE_STATE_SUCCESS
from web_access.gateway import PageGateway
from web_access.models import AccessPolicy, PageRequest, PageSnapshot


@pytest.mark.asyncio
async def test_gateway_http_replay_preserves_cookie_jar_and_retry_metadata() -> None:
    class _ReplayExecutor:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
            del policy
            session_ctx.state["cookie_jar"] = {"_safe": "token", "sid": "cookie-2"}
            self.calls.append({"mode": mode, "session_key": session_ctx.session_key, "reused": session_ctx.reused})
            return PageSnapshot(
                ok=True,
                url=request.url,
                final_url="https://sehuatang.org/thread-1001-1-1.html",
                mode=mode,
                status=200,
                html=_x1080x_detail_success_html(),
                text="OK magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678",
                title="OK",
                metadata={
                    "transport_ok": True,
                    "challenge_kind": "sehuatang_safe_gate",
                    "http_retry_count": 1,
                    "http_retry_exhausted": False,
                    "cookies_updated": True,
                },
                errors=[],
                page_state=PAGE_STATE_SUCCESS,
            )

    executor = _ReplayExecutor()
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE, allow_stealth_fallback=False)),
        executor_manager=executor,  # type: ignore[arg-type]
    )

    snapshot = await gateway.open(
        PageRequest(
            source="sehuatang",
            url="https://sehuatang.org/thread-1001-1-1.html",
            purpose="detail",
            session_key="sehuatang:http-replay",
        )
    )
    bundle = gateway.export_state_bundle("sehuatang:http-replay")

    assert snapshot.ok is True
    assert snapshot.metadata["http_retry_count"] == 1
    assert bundle is not None
    assert bundle["cookies"] == [
        {"name": "_safe", "value": "token"},
        {"name": "sid", "value": "cookie-2"},
    ]
    assert bundle["page_referer"] == "https://sehuatang.org/thread-1001-1-1.html"
    assert bundle["diagnostics"] == {
        "last_final_url": "https://sehuatang.org/thread-1001-1-1.html",
        "last_status": 200,
        "challenge_kind": "sehuatang_safe_gate",
        "last_attempt_mode": "http",
    }


@pytest.mark.asyncio
async def test_gateway_failed_attempt_does_not_overwrite_page_referer() -> None:
    success = PageSnapshot(
        ok=True,
        url="https://sehuatang.org/thread-1001-1-1.html",
        final_url="https://sehuatang.org/thread-1001-1-1.html",
        mode=HTTP_MODE,
        status=200,
        html=_x1080x_detail_success_html(),
        text="OK magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678",
        title="OK",
        metadata={"transport_ok": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    failed = PageSnapshot(
        ok=False,
        url="https://sehuatang.org/thread-1001-1-1.html",
        final_url="https://sehuatang.org/member.php?mod=logging&action=login",
        mode=HTTP_MODE,
        status=403,
        html="<html><body>challenge</body></html>",
        text="challenge",
        title="challenge",
        metadata={"transport_ok": False, "challenge_kind": "cf_challenge"},
        errors=[],
        page_state=PAGE_STATE_CHALLENGE,
    )

    class _SuccessThenFailExecutor:
        def __init__(self) -> None:
            self.calls = 0

        async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
            del policy
            self.calls += 1
            if self.calls == 1:
                session_ctx.state["cookie_jar"] = {"session_cookie": "success"}
                return success
            session_ctx.state["cookie_jar"] = {"session_cookie": "failed"}
            return failed

    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE, allow_stealth_fallback=False)),
        executor_manager=_SuccessThenFailExecutor(),  # type: ignore[arg-type]
    )
    request = PageRequest(
        source="sehuatang",
        url="https://sehuatang.org/thread-1001-1-1.html",
        purpose="detail",
        session_key="sehuatang:canonical-preserve",
    )

    first = await gateway.open(request)
    second = await gateway.open(request)
    bundle = gateway.export_state_bundle("sehuatang:canonical-preserve")

    assert first.ok is True
    assert second.ok is False
    assert bundle is not None
    assert bundle["cookies"] == [{"name": "session_cookie", "value": "success"}]
    assert bundle["page_referer"] == "https://sehuatang.org/thread-1001-1-1.html"
    assert bundle["diagnostics"] == {
        "last_final_url": "https://sehuatang.org/member.php?mod=logging&action=login",
        "last_status": 403,
        "challenge_kind": "cf_challenge",
        "last_attempt_mode": "http",
    }


@pytest.mark.asyncio
async def test_gateway_state_bundle_diagnostics_include_solver_metadata() -> None:
    class _SolverMetadataExecutor:
        async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
            del policy
            session_ctx.state["cookie_jar"] = {"solver_cookie": "token"}
            session_ctx.state["solver_trace"] = [
                {
                    "challenge_kind": "cf_js_challenge",
                    "solver_name": "cloudflare_js",
                    "solver_ok": True,
                    "solver_replay_count": 1,
                    "solver_failure_reason": None,
                }
            ]
            return PageSnapshot(
                ok=True,
                url=request.url,
                final_url=request.url,
                mode=mode,
                status=200,
                html=_x1080x_detail_success_html(),
                text="OK magnet:?xt=urn:btih:1234567890abcdef1234567890abcdef12345678",
                title="OK",
                metadata={
                    "transport_ok": True,
                    "challenge_kind": "cf_js_challenge",
                    "solver_name": "cloudflare_js",
                    "solver_ok": True,
                    "solver_replay_count": 1,
                },
                errors=[],
                page_state=PAGE_STATE_SUCCESS,
            )

    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE, allow_stealth_fallback=False)),
        executor_manager=_SolverMetadataExecutor(),  # type: ignore[arg-type]
    )

    snapshot = await gateway.open(
        PageRequest(
            source="x1080x",
            url="https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288",
            purpose="detail",
            session_key="x1080x:solver-meta",
        )
    )
    bundle = gateway.export_state_bundle("x1080x:solver-meta")

    assert snapshot.ok is True
    assert bundle is not None
    assert bundle["diagnostics"]["solver_name"] == "cloudflare_js"
    assert bundle["diagnostics"]["solver_ok"] is True
    assert bundle["diagnostics"]["solver_replay_count"] == 1


@pytest.mark.asyncio
async def test_gateway_circuit_open_preserves_latest_solver_diagnostics() -> None:
    class _AlwaysCfBlockedExecutor:
        async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
            del policy
            session_ctx.state["solver_trace"] = [
                {
                    "challenge_kind": "cf_js_challenge",
                    "solver_name": "cloudflare_js",
                    "solver_ok": False,
                    "solver_replay_count": 0,
                    "solver_failure_reason": "interactive_turnstile_required",
                }
            ]
            return PageSnapshot(
                ok=False,
                url=request.url,
                final_url=request.url,
                mode=mode,
                status=403,
                html="<html><title>Just a moment...</title></html>",
                text="challenge",
                title="Just a moment...",
                metadata={
                    "transport_ok": False,
                    "challenge_kind": "cf_js_challenge",
                    "solver_name": "cloudflare_js",
                    "solver_ok": False,
                    "solver_replay_count": 0,
                    "solver_failure_reason": "interactive_turnstile_required",
                },
                errors=[],
                page_state=PAGE_STATE_CHALLENGE,
            )

    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE, allow_stealth_fallback=False)),
        executor_manager=_AlwaysCfBlockedExecutor(),  # type: ignore[arg-type]
    )
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288",
        purpose="detail",
        session_key="x1080x:circuit-meta",
    )

    first = await gateway.open(request)
    second = await gateway.open(request)
    third = await gateway.open(request)
    fourth = await gateway.open(request)

    assert first.metadata["solver_name"] == "cloudflare_js"
    assert second.metadata["solver_name"] == "cloudflare_js"
    assert third.metadata["solver_name"] == "cloudflare_js"
    assert fourth.page_state == "circuit_open"
    assert fourth.metadata["challenge_kind"] == "cf_js_challenge"
    assert fourth.metadata["solver_name"] == "cloudflare_js"
    assert fourth.metadata["solver_ok"] is False
    assert fourth.metadata["solver_replay_count"] == 0
    assert fourth.metadata["solver_failure_reason"] == "interactive_turnstile_required"
