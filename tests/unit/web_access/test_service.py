from __future__ import annotations

import asyncio
from urllib.parse import urlparse

import pytest

from web_access.models import AccessPolicy, PageRequest, PageSnapshot
from web_access.service import SHARED_SESSION_MANAGER, GatewayService, get_or_create_page_service


def _snapshot(url: str, *, ok: bool = True, status: int | None = 200, error: str | None = None) -> PageSnapshot:
    return PageSnapshot(
        ok=ok,
        url=url,
        final_url=url,
        mode="http",
        status=status,
        html="<html></html>" if ok else None,
        text="ok" if ok else None,
        title="OK" if ok else None,
        metadata={"policy_name": "test", "timing_total_ms": 1},
        errors=[error] if error else [],
        page_state="success" if ok else "error",
    )


def _request(url: str) -> PageRequest:
    return PageRequest(source="unit", url=url, purpose="test")


class _TrackingGateway:
    def __init__(self, *, delays: dict[str, float] | None = None, failures: set[str] | None = None) -> None:
        self.delays = delays or {}
        self.failures = failures or set()
        self.calls: list[str] = []
        self.current_by_host: dict[str, int] = {}
        self.max_by_host: dict[str, int] = {}

    async def open(self, request: PageRequest) -> PageSnapshot:
        url = request.url
        host = (urlparse(url).hostname or "").lower()
        self.calls.append(url)
        self.current_by_host[host] = self.current_by_host.get(host, 0) + 1
        self.max_by_host[host] = max(self.max_by_host.get(host, 0), self.current_by_host[host])
        try:
            await asyncio.sleep(self.delays.get(url, 0.01))
            if url in self.failures:
                raise RuntimeError(f"boom: {url}")
            return _snapshot(url)
        finally:
            self.current_by_host[host] -= 1

    def list_metrics(self) -> dict[str, object]:
        return {}

    def list_health(self) -> dict[str, object]:
        return {}

    def list_domain_governance(self) -> dict[str, object]:
        return {}

    def list_sessions(self) -> dict[str, object]:
        return {}

    async def shutdown(self) -> None:
        return None


class _PolicyResolver:
    def resolve_policy(self, request: PageRequest) -> AccessPolicy:
        return AccessPolicy(
            name="unit",
            primary_mode="http",
            allow_stealth_fallback=False,
            timeout_ms=15000,
            use_session=True,
            cache_ttl_sec=0,
            cache_failure_ttl_sec=0,
        )

    def resolve_runtime_hints(self, request: PageRequest, policy: AccessPolicy) -> dict[str, object]:
        del request, policy
        return {}

    def resolve_stealth_backend(self, request: PageRequest, policy: AccessPolicy) -> str:
        del request, policy
        return "cloakbrowser"

    def resolve_cache_ttl(self, policy: AccessPolicy, *, snapshot_state: str) -> int:
        del policy, snapshot_state
        return 0

    def list_domain_rules(self) -> list[dict[str, object]]:
        return []


class _RuntimeCtxRecorder:
    def __init__(self) -> None:
        self.runtime_proxy_values: list[object] = []
        self.reused_values: list[bool] = []

    async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
        del mode, policy
        runtime_ctx = session_ctx.state.get("runtime_ctx") or {}
        self.runtime_proxy_values.append(runtime_ctx.get("network_proxy_url") if isinstance(runtime_ctx, dict) else None)
        self.reused_values.append(bool(session_ctx.reused))
        return _snapshot(request.url)


@pytest.mark.asyncio
async def test_open_many_limits_concurrency_per_host() -> None:
    gateway = _TrackingGateway()
    service = GatewayService(gateway=gateway, max_per_host=2)
    requests = [_request(f"https://example.com/{idx}") for idx in range(6)]

    result = await service.open_many(requests)

    assert result["total"] == 6
    assert result["ok"] == 6
    assert result["failed"] == 0
    assert gateway.max_by_host["example.com"] == 2


@pytest.mark.asyncio
async def test_open_many_preserves_input_order_when_responses_finish_out_of_order() -> None:
    slow = "https://example.com/slow"
    fast = "https://example.com/fast"
    gateway = _TrackingGateway(delays={slow: 0.03, fast: 0.0})
    service = GatewayService(gateway=gateway, max_per_host=2)

    result = await service.open_many([_request(slow), _request(fast)])

    assert [item["url"] for item in result["results"]] == [slow, fast]


@pytest.mark.asyncio
async def test_open_many_isolates_single_request_exception() -> None:
    bad = "https://example.com/bad"
    good = "https://example.com/good"
    gateway = _TrackingGateway(failures={bad})
    service = GatewayService(gateway=gateway, max_per_host=2)

    result = await service.open_many([_request(good), _request(bad), _request("https://other.test/ok")])

    assert result["total"] == 3
    assert result["ok"] == 2
    assert result["failed"] == 1
    failed = [item for item in result["results"] if not item["ok"]]
    assert failed[0]["url"] == bad
    assert failed[0]["status"] is None
    assert failed[0]["page_state"] == "error"


def test_gateway_service_uses_shared_session_manager_by_default() -> None:
    first = GatewayService()
    second = GatewayService()

    assert first.gateway.session_manager is second.gateway.session_manager


def test_get_or_create_page_service_isolates_session_manager_across_distinct_contexts() -> None:
    ctx_a: dict[str, object] = {"network_timeout_s": 25}
    ctx_b: dict[str, object] = {"network_timeout_s": 25}

    service_a = get_or_create_page_service(ctx_a)
    service_b = get_or_create_page_service(ctx_b)

    assert service_a is not service_b
    assert service_a.gateway is not service_b.gateway
    assert service_a.gateway.session_manager is not service_b.gateway.session_manager


@pytest.mark.asyncio
async def test_get_or_create_page_service_isolates_runtime_ctx_across_distinct_contexts() -> None:
    session_key = "unit-runtime-ctx-isolation"
    SHARED_SESSION_MANAGER.destroy(session_key)
    ctx_a: dict[str, object] = {"network_timeout_s": 25, "network_proxy_url": "http://proxy-a"}
    ctx_b: dict[str, object] = {"network_timeout_s": 25, "network_proxy_url": "http://proxy-b"}
    service_a = get_or_create_page_service(ctx_a)
    service_b = get_or_create_page_service(ctx_b)
    recorder = _RuntimeCtxRecorder()
    service_a.gateway.policy_resolver = _PolicyResolver()
    service_b.gateway.policy_resolver = _PolicyResolver()
    service_a.gateway.executor_manager = recorder
    service_b.gateway.executor_manager = recorder
    request = PageRequest(source="unit", url="https://example.test/", purpose="test", session_key=session_key)

    try:
        await service_a.open(request)
        await service_b.open(request)
    finally:
        SHARED_SESSION_MANAGER.destroy(session_key)

    assert recorder.runtime_proxy_values == ["http://proxy-a", "http://proxy-b"]
    assert recorder.reused_values == [False, False]
    assert service_a.gateway.session_manager is not service_b.gateway.session_manager


@pytest.mark.asyncio
async def test_closing_one_shared_gateway_service_does_not_clear_global_sessions() -> None:
    first = GatewayService()
    second = GatewayService()
    session_key = "unit-shared-session-close"

    SHARED_SESSION_MANAGER.destroy(session_key)
    first.gateway.session_manager.get(session_key=session_key, mode="http")

    matching_before = [row for row in SHARED_SESSION_MANAGER.list_sessions() if row["session_key"] == session_key]
    assert len(matching_before) == 1

    await first.close()

    matching_after = [row for row in SHARED_SESSION_MANAGER.list_sessions() if row["session_key"] == session_key]
    assert len(matching_after) == 1
    assert second.gateway.session_manager is SHARED_SESSION_MANAGER

    SHARED_SESSION_MANAGER.destroy(session_key)


@pytest.mark.asyncio
async def test_closing_shared_gateway_service_with_clear_sessions_clears_global_sessions() -> None:
    service = GatewayService()
    session_key = "unit-shared-session-clear"

    SHARED_SESSION_MANAGER.destroy(session_key)
    service.gateway.session_manager.get(session_key=session_key, mode="http")

    matching_before = [row for row in SHARED_SESSION_MANAGER.list_sessions() if row["session_key"] == session_key]
    assert len(matching_before) == 1

    await service.close(clear_sessions=True)

    matching_after = [row for row in SHARED_SESSION_MANAGER.list_sessions() if row["session_key"] == session_key]
    assert matching_after == []
