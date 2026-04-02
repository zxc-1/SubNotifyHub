from __future__ import annotations

from urllib.parse import urlparse

from crawler.fetchers.http import HttpFetcher
from web_access.constants import HTTP_MODE, PAGE_STATE_UNKNOWN
from web_access.exceptions import ExecutorFailedError
from web_access.models import PageRequest, PageSnapshot
from web_access.sessions import SessionContext


class HttpExecutor:
    mode = HTTP_MODE

    def __init__(self, *, base_ctx: dict | None = None) -> None:
        self.base_ctx = base_ctx or {}

    async def run(self, request: PageRequest, session_ctx: SessionContext) -> PageSnapshot:
        del session_ctx
        timeout_ms = int(request.timeout_ms or 15000)
        timeout_s = max(1.0, timeout_ms / 1000.0)
        fetcher = HttpFetcher(
            user_agent=str(self.base_ctx.get("network_user_agent") or "").strip() or None,
            proxy_url=str(self.base_ctx.get("network_proxy_url") or "").strip() or None,
            timeout_s=timeout_s,
        )
        try:
            html = await fetcher.get_text(
                request.url,
                headers=request.extra_headers or None,
                timeout=timeout_s,
            )
        except Exception as exc:
            raise ExecutorFailedError(f"HTTP executor failed for {request.url}: {exc}") from exc
        return PageSnapshot(
            ok=bool(html),
            url=request.url,
            final_url=request.url,
            mode=self.mode,
            status=None,
            html=html,
            text=html,
            title=None,
            metadata={
                "transport_ok": bool(html),
                "selector_found": False,
                "selector_wait_attempted": False,
                "host": str(urlparse(request.url).hostname or ""),
            },
            errors=[],
            page_state=PAGE_STATE_UNKNOWN,
        )
