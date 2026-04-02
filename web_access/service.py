from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import urlparse

from .asset_service import AssetService
from .gateway import PageGateway
from .models import PageRequest, PageSnapshot


@dataclass(slots=True)
class ServiceRunResult:
    snapshot: PageSnapshot
    request: PageRequest


class GatewayService:
    def __init__(self, gateway: PageGateway | None = None, *, max_per_host: int = 4) -> None:
        self.gateway = gateway or PageGateway()
        self.max_per_host = max_per_host

    async def open(self, request: PageRequest) -> PageSnapshot:
        return await self.gateway.open(request)

    async def open_many(self, requests: Iterable[PageRequest]) -> dict[str, Any]:
        results: list[ServiceRunResult] = []
        host_counts: dict[str, int] = {}
        for request in requests:
            host = (urlparse(request.url).hostname or "").lower()
            host_counts[host] = host_counts.get(host, 0) + 1
            snapshot = await self.gateway.open(request)
            results.append(ServiceRunResult(snapshot=snapshot, request=request))
        return {
            "total": len(results),
            "ok": sum(1 for item in results if item.snapshot.ok),
            "failed": sum(1 for item in results if not item.snapshot.ok),
            "hosts": host_counts,
            "results": [
                {
                    "url": item.request.url,
                    "mode": item.snapshot.mode,
                    "page_state": item.snapshot.page_state,
                    "ok": item.snapshot.ok,
                    "status": item.snapshot.status,
                    "policy_name": item.snapshot.metadata.get("policy_name"),
                    "timing_total_ms": item.snapshot.metadata.get("timing_total_ms"),
                }
                for item in results
            ],
            "limits": {"max_per_host": self.max_per_host},
        }

    def report(self) -> dict[str, Any]:
        return {
            "metrics": self.gateway.list_metrics(),
            "health": self.gateway.list_health(),
            "domain_governance": self.gateway.list_domain_governance(),
            "sessions": self.gateway.list_sessions(),
        }

    async def close(self) -> None:
        await self.gateway.shutdown()


page_service = GatewayService(PageGateway())
asset_service = AssetService(page_gateway=page_service.gateway)


def get_or_create_page_service(ctx: dict[str, Any]) -> GatewayService:
    current = ctx.get("web_access_service")
    if isinstance(current, GatewayService):
        return current
    service = GatewayService(PageGateway(base_ctx=ctx))
    ctx["web_access_service"] = service
    return service
