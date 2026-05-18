from __future__ import annotations

from urllib.parse import urlparse

from crawler.fetchers.http import HttpFetcher
from crawler.utils.anti_bot import extract_sehuatang_safeid, looks_like_sehuatang_safe_gate
from crawler.utils.page_signals import assess_sehuatang_detail_page, assess_sehuatang_list_page
from web_access.constants import HTTP_MODE, PAGE_STATE_CHALLENGE, PAGE_STATE_SUCCESS, PAGE_STATE_UNKNOWN
from web_access.exceptions import ExecutorFailedError
from web_access.models import PageRequest, PageSnapshot
from web_access.sessions import SessionContext


class HttpExecutor:
    mode = HTTP_MODE
    _MAX_HTTP_REPLAY = 1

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
        cookie_jar = dict(request_cookies) if isinstance(request_cookies, dict) else {}
        page_transport_chain = ["http"]
        response = await self._request_once(fetcher, request=request, headers=headers, cookies=cookie_jar or None, timeout_s=timeout_s)
        html = response.text
        challenge_kind = None
        safe_gate_resolved = False
        http_retry_count = 0
        safeid = None
        if self._is_sehuatang_safe_gate(request=request, html=html):
            challenge_kind = "sehuatang_safe_gate"
            safeid = extract_sehuatang_safeid(html)
            if safeid and http_retry_count < self._MAX_HTTP_REPLAY:
                session_ctx.state["safeid"] = safeid
                site_state = dict(session_ctx.state.get("site_state") or {})
                site_state["safeid"] = safeid
                session_ctx.state["site_state"] = site_state
                cookie_jar["_safe"] = safeid
                page_transport_chain.append("http_replay")
                http_retry_count = 1
                response = await self._request_once(fetcher, request=request, headers=headers, cookies=cookie_jar, timeout_s=timeout_s)
                html = response.text
                safe_gate_resolved = self._has_positive_signal(request=request, html=html)
        response_cookies = dict(response.cookies or {})
        if response_cookies:
            cookie_jar.update({str(key): str(value) for key, value in response_cookies.items() if str(key).strip()})
        if cookie_jar:
            session_ctx.state["cookie_jar"] = dict(cookie_jar)
        session_ctx.state["last_final_url"] = response.final_url or request.url
        session_ctx.state["last_status"] = response.status
        session_ctx.state["last_attempt_mode"] = self.mode
        if challenge_kind:
            session_ctx.state["challenge_kind"] = challenge_kind
        if self._has_positive_signal(request=request, html=html):
            page_state = PAGE_STATE_SUCCESS
        elif challenge_kind:
            page_state = PAGE_STATE_CHALLENGE
        else:
            page_state = PAGE_STATE_UNKNOWN
        return PageSnapshot(
            ok=page_state == PAGE_STATE_SUCCESS,
            url=request.url,
            final_url=response.final_url or request.url,
            mode=self.mode,
            status=response.status,
            html=html,
            text=html,
            title=None,
            metadata={
                "transport_ok": bool(html) and page_state == PAGE_STATE_SUCCESS,
                "selector_found": page_state == PAGE_STATE_SUCCESS,
                "selector_wait_attempted": False,
                "host": str(urlparse(request.url).hostname or ""),
                "status": response.status,
                "final_url": response.final_url or request.url,
                "response_headers_sample": dict(response.headers),
                "cookies_updated": bool(response.cookies or response.set_cookie_headers),
                "challenge_kind": challenge_kind,
                "safe_gate_resolved": safe_gate_resolved,
                "http_retry_count": http_retry_count,
                "http_retry_exhausted": bool(challenge_kind and not safe_gate_resolved and (http_retry_count >= self._MAX_HTTP_REPLAY or not safeid)),
                "page_transport_chain": page_transport_chain,
                "stealth_attempt_count": 0,
            },
            errors=[],
            page_state=page_state,
        )

    @staticmethod
    def _is_sehuatang_safe_gate(*, request: PageRequest, html: str) -> bool:
        return str(request.source or "").strip().lower() == "sehuatang" and looks_like_sehuatang_safe_gate(html)

    @staticmethod
    def _has_positive_signal(*, request: PageRequest, html: str) -> bool:
        source = str(request.source or "").strip().lower()
        purpose = str(request.purpose or "").strip().lower()
        if source != "sehuatang":
            return bool(html)
        assessment = assess_sehuatang_detail_page(html) if purpose == "detail" else assess_sehuatang_list_page(html)
        return bool(assessment.success)

    @staticmethod
    async def _request_once(fetcher: HttpFetcher, *, request: PageRequest, headers: dict[str, str], cookies: dict[str, str] | None, timeout_s: float):
        try:
            return await fetcher.get_text_response(
                request.url,
                headers=headers or None,
                cookies=cookies,
                timeout=timeout_s,
            )
        except Exception as exc:
            raise ExecutorFailedError(f"HTTP executor failed for {request.url}: {exc}") from exc
