from __future__ import annotations

import pytest

from web_access.constants import PAGE_STATE_SUCCESS, STEALTH_MODE
from web_access.exceptions import ExecutorFailedError
from web_access.executors.manager import ExecutorManager
from web_access.executors.stealth_backends.base import StealthRunResult
from web_access.executors.stealth_executor import StealthExecutor
from web_access.models import AccessPolicy, PageRequest
from web_access.sessions import SessionContext


class _FakeStealthBackend:
    name = "fake"

    async def run(self, *, request: PageRequest, session_ctx: SessionContext, policy: AccessPolicy) -> StealthRunResult:
        del request, session_ctx, policy
        return StealthRunResult(
            final_url="https://example.com/ok",
            status=200,
            html="<html><body>ok</body></html>",
            text="ok",
            title="OK",
            transport_ok=True,
            metadata={"selector_found": True, "page_state": PAGE_STATE_SUCCESS},
        )


def _policy(**kwargs) -> AccessPolicy:
    return AccessPolicy(
        name="test",
        primary_mode=STEALTH_MODE,
        allow_stealth_fallback=True,
        timeout_ms=1000,
        stealth_backend="cloakbrowser",
        allowed_stealth_backends=("cloakbrowser",),
        **kwargs,
    )


@pytest.mark.asyncio
async def test_stealth_executor_preserves_success_from_backend_result() -> None:
    snapshot = await StealthExecutor(backend=_FakeStealthBackend()).run(
        PageRequest(source="x", url="https://example.com", purpose="list"),
        SessionContext(session_key="x:stealth", mode=STEALTH_MODE),
        _policy(),
    )

    assert snapshot.ok is True
    assert snapshot.page_state == PAGE_STATE_SUCCESS
    assert snapshot.metadata["transport_ok"] is True
    assert snapshot.metadata["stealth_backend"] == "fake"


@pytest.mark.asyncio
async def test_executor_manager_rejects_request_backend_outside_policy_allowlist() -> None:
    manager = ExecutorManager()
    with pytest.raises(ExecutorFailedError) as exc:
        await manager.run(
            STEALTH_MODE,
            PageRequest(source="x", url="https://example.com", purpose="list", stealth_backend="undetected_chromedriver"),
            SessionContext(session_key="x:stealth", mode=STEALTH_MODE),
            _policy(),
        )

    assert exc.value.error_code == "STEALTH_BACKEND_NOT_ALLOWED"


@pytest.mark.asyncio
async def test_executor_manager_preheat_rejects_backend_outside_policy_allowlist() -> None:
    manager = ExecutorManager()
    with pytest.raises(ExecutorFailedError) as exc:
        await manager.preheat(
            mode=STEALTH_MODE,
            request=PageRequest(source="x", url="https://example.com", purpose="list", stealth_backend="undetected_chromedriver"),
            session_ctx=SessionContext(session_key="x:stealth", mode=STEALTH_MODE),
            policy=_policy(),
        )

    assert exc.value.error_code == "STEALTH_BACKEND_NOT_ALLOWED"
