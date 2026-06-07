from __future__ import annotations

from urllib.parse import urlparse

from crawler.fetchers.http import HttpFetcher
from crawler.utils.page_signals import (
    assess_sehuatang_detail_page,
    assess_sehuatang_list_page,
    has_t66y_positive_signal,
    has_x1080x_positive_signal,
)
from web_access.challenge_detectors import detect_http_challenge_kind
from web_access.challenge_engine import ChallengeEngine
from web_access.challenge_solvers import default_challenge_solvers
from web_access.constants import HTTP_MODE, PAGE_STATE_CHALLENGE, PAGE_STATE_HTTP_ERROR, PAGE_STATE_SUCCESS, PAGE_STATE_UNKNOWN
from web_access.exceptions import ExecutorFailedError
from web_access.models import PageRequest, PageSnapshot
from web_access.sessions import SessionContext


class HttpExecutor:
    mode = HTTP_MODE
    _MAX_HTTP_REPLAY = 1

    def __init__(self, *, base_ctx: dict | None = None, challenge_engine: ChallengeEngine | None = None) -> None:
        self.base_ctx = base_ctx or {}
        self.challenge_engine = challenge_engine or ChallengeEngine(solvers=default_challenge_solvers())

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
        raw_challenge_kind = detect_http_challenge_kind(
            source=request.source,
            purpose=request.purpose,
            html=html,
            status=response.status,
            headers=response.headers,
            final_url=response.final_url or request.url,
        )
        challenge_kind = self._metadata_challenge_kind(raw_challenge_kind, request=request)
        solver_result: dict[str, object] = {}
        solver_replay_count = 0
        if raw_challenge_kind:
            response, html, solver_result, solver_replay_count = await self._solve_detected_challenge(
                fetcher=fetcher,
                request=request,
                session_ctx=session_ctx,
                headers=headers,
                cookie_jar=cookie_jar,
                timeout_s=timeout_s,
                response=response,
                html=html,
                raw_challenge_kind=raw_challenge_kind,
                page_transport_chain=page_transport_chain,
            )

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
        safe_gate_resolved = bool(
            challenge_kind == "sehuatang_safe_gate" and self._has_positive_signal(request=request, html=html, final_url=response.final_url or request.url)
        )
        solver_ok = bool(solver_result.get("solver_ok")) if solver_result else False
        status_ok = self._is_success_status(response.status)
        if status_ok and self._has_positive_signal(request=request, html=html, final_url=response.final_url or request.url):
            page_state = PAGE_STATE_SUCCESS
        elif challenge_kind:
            page_state = PAGE_STATE_CHALLENGE
        elif not status_ok:
            page_state = PAGE_STATE_HTTP_ERROR
        else:
            page_state = PAGE_STATE_UNKNOWN
        http_retry_exhausted = bool(challenge_kind and page_state != PAGE_STATE_SUCCESS and not bool(solver_result.get("allow_replay")))
        if challenge_kind and page_state != PAGE_STATE_SUCCESS and bool(solver_result.get("allow_replay")):
            http_retry_exhausted = solver_replay_count >= max(1, int(solver_result.get("max_replay") or 0))
        metadata = {
            "transport_ok": status_ok and page_state == PAGE_STATE_SUCCESS,
            "selector_found": page_state == PAGE_STATE_SUCCESS,
            "selector_wait_attempted": False,
            "host": str(urlparse(request.url).hostname or ""),
            "status": response.status,
            "final_url": response.final_url or request.url,
            "response_headers_sample": dict(response.headers),
            "cookies_updated": bool(response.cookies or response.set_cookie_headers),
            "challenge_kind": challenge_kind,
            "challenge_engine_kind": raw_challenge_kind,
            "safe_gate_resolved": safe_gate_resolved,
            "http_retry_count": solver_replay_count,
            "http_retry_exhausted": http_retry_exhausted,
            "page_transport_chain": page_transport_chain,
            "stealth_attempt_count": 0,
            "solver_name": solver_result.get("solver_name"),
            "solver_ok": solver_ok if solver_result else None,
            "solver_failure_reason": solver_result.get("solver_failure_reason"),
            "solver_replay_count": solver_replay_count,
            **dict(getattr(response, "metadata", None) or {}),
        }
        if raw_challenge_kind == "cf_js_challenge":
            metadata["cf_mitigated"] = str(dict(response.headers).get("cf-mitigated") or "challenge")
            metadata["challenge_detected"] = True
            metadata["challenge_resolved"] = page_state == PAGE_STATE_SUCCESS
        return PageSnapshot(
            ok=page_state == PAGE_STATE_SUCCESS,
            url=request.url,
            final_url=response.final_url or request.url,
            mode=self.mode,
            status=response.status,
            html=html,
            text=html,
            title=None,
            metadata=metadata,
            errors=[],
            page_state=page_state,
        )

    async def _solve_detected_challenge(
        self,
        *,
        fetcher: HttpFetcher,
        request: PageRequest,
        session_ctx: SessionContext,
        headers: dict[str, str],
        cookie_jar: dict[str, str],
        timeout_s: float,
        response,
        html: str,
        raw_challenge_kind: str,
        page_transport_chain: list[str],
    ):
        solver_result = await self.challenge_engine.apply_solver(
            challenge_kind=raw_challenge_kind,
            source=request.source,
            purpose=request.purpose,
            html=html,
            status=response.status,
            headers=response.headers,
            final_url=response.final_url or request.url,
            session_state=session_ctx.state,
        )
        self._merge_solver_runtime_updates(
            session_ctx=session_ctx,
            cookie_jar=cookie_jar,
            headers=headers,
            raw_challenge_kind=raw_challenge_kind,
            solver_result=solver_result,
        )
        solver_replay_count = 0
        max_replay = max(0, int(solver_result.get("max_replay") or 0))
        if bool(solver_result.get("allow_replay")) and max_replay > 0:
            page_transport_chain.append("http_replay")
            solver_replay_count = 1
            response = await self._request_once(fetcher, request=request, headers=headers, cookies=cookie_jar or None, timeout_s=timeout_s)
            html = response.text
        solver_result["solver_replay_count"] = solver_replay_count
        self._update_latest_solver_trace(session_ctx.state, solver_result)
        return response, html, solver_result, solver_replay_count

    @staticmethod
    def _merge_solver_runtime_updates(
        *,
        session_ctx: SessionContext,
        cookie_jar: dict[str, str],
        headers: dict[str, str],
        raw_challenge_kind: str,
        solver_result: dict[str, object],
    ) -> None:
        session_cookies = session_ctx.state.get("cookie_jar")
        if isinstance(session_cookies, dict):
            cookie_jar.update({str(key): str(value) for key, value in session_cookies.items() if str(key).strip()})
        if raw_challenge_kind == "safe_gate":
            safeid = str(dict(solver_result.get("site_state_updates") or {}).get("safeid") or "").strip()
            if safeid:
                session_ctx.state["safeid"] = safeid
        extra_headers = {str(k): str(v) for k, v in dict(solver_result.get("extra_headers") or {}).items() if str(k).strip()}
        if extra_headers:
            headers.update(extra_headers)

    @staticmethod
    def _metadata_challenge_kind(raw_challenge_kind: str | None, *, request: PageRequest) -> str | None:
        if raw_challenge_kind == "safe_gate" and str(request.source or "").strip().lower() == "sehuatang":
            return "sehuatang_safe_gate"
        return raw_challenge_kind

    @staticmethod
    def _has_positive_signal(*, request: PageRequest, html: str, final_url: str | None = None) -> bool:
        source = str(request.source or "").strip().lower()
        purpose = str(request.purpose or "").strip().lower()
        if source == "sehuatang":
            assessment = assess_sehuatang_detail_page(html) if purpose == "detail" else assess_sehuatang_list_page(html)
            return bool(assessment.success)
        if source == "t66y":
            return has_t66y_positive_signal(html, purpose=purpose)
        if source == "x1080x":
            return has_x1080x_positive_signal(html, purpose=purpose, url=str(final_url or request.url or ""))
        return False

    @staticmethod
    def _is_success_status(status: int | None) -> bool:
        if status is None:
            return False
        return 200 <= int(status) < 400

    @staticmethod
    def _update_latest_solver_trace(session_state: dict, solver_result: dict[str, object]) -> None:
        trace = session_state.get("solver_trace")
        if not isinstance(trace, list) or not trace:
            return
        latest = trace[-1]
        if not isinstance(latest, dict):
            return
        if latest.get("solver_name") != solver_result.get("solver_name"):
            return
        if latest.get("challenge_kind") != solver_result.get("challenge_kind"):
            return
        latest["solver_replay_count"] = int(solver_result.get("solver_replay_count") or 0)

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
