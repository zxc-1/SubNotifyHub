from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import urlparse

from .asset_service import AssetService
from .gateway import PageGateway
from .models import PageRequest, PageSnapshot
from .sessions import SessionManager


@dataclass(slots=True)
class ServiceRunResult:
    snapshot: PageSnapshot
    request: PageRequest


class GatewayService:
    def __init__(self, gateway: PageGateway | None = None, *, max_per_host: int = 4) -> None:
        self.gateway = gateway or PageGateway(session_manager=SHARED_SESSION_MANAGER)
        self.max_per_host = max_per_host

    async def open(self, request: PageRequest) -> PageSnapshot:
        return await self.gateway.open(request)

    async def open_many(self, requests: Iterable[PageRequest]) -> dict[str, Any]:
        request_list = list(requests)
        host_counts: dict[str, int] = {}
        semaphores: dict[str, asyncio.Semaphore] = {}

        for request in request_list:
            host = (urlparse(request.url).hostname or "").lower()
            host_counts[host] = host_counts.get(host, 0) + 1
            semaphores.setdefault(host, asyncio.Semaphore(self.max_per_host))

        async def _open_one(request: PageRequest) -> ServiceRunResult:
            host = (urlparse(request.url).hostname or "").lower()
            async with semaphores[host]:
                try:
                    snapshot = await self.gateway.open(request)
                except Exception as exc:
                    snapshot = PageSnapshot(
                        ok=False,
                        url=request.url,
                        final_url=None,
                        mode=str(request.force_mode or "unknown"),
                        status=None,
                        html=None,
                        text=None,
                        title=None,
                        metadata={"error_type": type(exc).__name__},
                        errors=[str(exc)],
                        page_state="error",
                    )
                return ServiceRunResult(snapshot=snapshot, request=request)

        results = await asyncio.gather(*(_open_one(request) for request in request_list))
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

    async def close(self, *, clear_sessions: bool = False) -> None:
        await self.gateway.shutdown(clear_sessions=clear_sessions)


SHARED_SESSION_MANAGER = SessionManager()

page_service = GatewayService(PageGateway(session_manager=SHARED_SESSION_MANAGER))
asset_service = AssetService(page_gateway=page_service.gateway)


def get_or_create_page_service(ctx: dict[str, Any]) -> GatewayService:
    current = ctx.get("web_access_service")
    if isinstance(current, GatewayService):
        return current
    service = GatewayService(PageGateway(base_ctx=ctx, session_manager=SHARED_SESSION_MANAGER))
    ctx["web_access_service"] = service
    return service
