from __future__ import annotations

import asyncio
from urllib.parse import urlparse

import pytest

from web_access.models import PageRequest, PageSnapshot
from web_access.service import GatewayService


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
