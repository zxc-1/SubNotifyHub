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
            session_ctx.state["cookie_jar"] = {"cf_clearance": "token", "sid": "cookie-2"}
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
        {"name": "cf_clearance", "value": "token"},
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
                session_ctx.state["cookie_jar"] = {"cf_clearance": "success"}
                return success
            session_ctx.state["cookie_jar"] = {"cf_clearance": "failed"}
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
    assert bundle["cookies"] == [{"name": "cf_clearance", "value": "success"}]
    assert bundle["page_referer"] == "https://sehuatang.org/thread-1001-1-1.html"
    assert bundle["diagnostics"] == {
        "last_final_url": "https://sehuatang.org/member.php?mod=logging&action=login",
        "last_status": 403,
        "challenge_kind": "cf_challenge",
        "last_attempt_mode": "http",
    }
