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

    @staticmethod
    def _build_browser_like_headers(request: PageRequest) -> dict[str, str]:
        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Upgrade-Insecure-Requests": "1",
        }
        if request.referer:
            headers["Referer"] = request.referer
        headers.update(dict(request.extra_headers or {}))
        return headers

    async def run(self, request: PageRequest, session_ctx: SessionContext) -> PageSnapshot:
        timeout_ms = int(request.timeout_ms or 15000)
        timeout_s = max(1.0, timeout_ms / 1000.0)
        fetcher = HttpFetcher(
            user_agent=str(self.base_ctx.get("network_user_agent") or "").strip() or None,
            proxy_url=str(self.base_ctx.get("network_proxy_url") or "").strip() or None,
            timeout_s=timeout_s,
        )
        headers = self._build_browser_like_headers(request)
        request_cookies = session_ctx.state.get("cookie_jar")
        merged_cookies = dict(request_cookies) if isinstance(request_cookies, dict) else None
        try:
            response = await fetcher.get_text_response(
                request.url,
                headers=headers or None,
                cookies=merged_cookies,
                timeout=timeout_s,
            )
        except Exception as exc:
            raise ExecutorFailedError(f"HTTP executor failed for {request.url}: {exc}") from exc
        response_cookies = dict(response.cookies or {})
        if response_cookies:
            next_cookie_jar = dict(merged_cookies or {})
            next_cookie_jar.update({str(key): str(value) for key, value in response_cookies.items() if str(key).strip()})
            session_ctx.state["cookie_jar"] = next_cookie_jar
        elif merged_cookies is not None:
            session_ctx.state["cookie_jar"] = dict(merged_cookies)
        session_ctx.state["last_final_url"] = response.final_url or request.url
        session_ctx.state["last_status"] = response.status
        session_ctx.state["last_attempt_mode"] = self.mode
        html = response.text
        return PageSnapshot(
            ok=bool(html),
            url=request.url,
            final_url=response.final_url or request.url,
            mode=self.mode,
            status=response.status,
            html=html,
            text=html,
            title=None,
            metadata={
                "transport_ok": bool(html),
                "selector_found": False,
                "selector_wait_attempted": False,
                "host": str(urlparse(request.url).hostname or ""),
                "status": response.status,
                "final_url": response.final_url or request.url,
                "response_headers_sample": dict(response.headers),
                "cookies_updated": bool(response.cookies or response.set_cookie_headers),
            },
            errors=[],
            page_state=PAGE_STATE_UNKNOWN,
        )
