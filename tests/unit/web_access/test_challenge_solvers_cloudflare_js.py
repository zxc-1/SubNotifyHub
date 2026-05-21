from __future__ import annotations

import pytest

from crawler.fetchers.http import HttpTextResponse
from web_access.challenge_solvers.cloudflare_js import CloudflareJsSolver
from web_access.constants import PAGE_STATE_SUCCESS
from web_access.executors.http_executor import HttpExecutor
from web_access.models import PageRequest
from web_access.sessions import SessionContext


@pytest.mark.asyncio
async def test_cloudflare_js_solver_marks_interactive_challenge_as_turnstile_required() -> None:
    solver = CloudflareJsSolver()
    html = """
    <!DOCTYPE html>
    <html>
      <head><title>Just a moment...</title></head>
      <body>
        <script>window._cf_chl_opt={cvId:'3',cZone:'agaghhh.cc',cType:'interactive',cRay:'ray-1',cH:'hash-1'};</script>
        <script src="https://challenges.cloudflare.com/turnstile/v0/g/825e783f7fae/api.js?onload=GHkYU6&render=explicit"></script>
      </body>
    </html>
    """

    result = await solver.solve(
        {
            "source": "x1080x",
            "purpose": "list",
            "html": html,
            "status": 403,
            "headers": {"cf-mitigated": "challenge", "server": "cloudflare"},
            "final_url": "https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        }
    )

    assert result["solver_name"] == "cloudflare_js"
    assert result["solver_ok"] is False
    assert result["allow_replay"] is False
    assert result["site_state_updates"]["cf_js_probe_seen"] is True
    assert result["site_state_updates"]["cf_challenge_type"] == "interactive"
    assert result["site_state_updates"]["cf_ray"] == "ray-1"
    assert result["site_state_updates"]["cf_turnstile_required"] is True
    assert result["site_state_updates"]["cf_http_only_failure"] == "interactive_turnstile_required"
    assert result["solver_failure_reason"] == "interactive_turnstile_required"


@pytest.mark.asyncio
async def test_cloudflare_js_solver_does_not_replay_preseeded_clearance_token() -> None:
    solver = CloudflareJsSolver()

    result = await solver.solve(
        {
            "source": "x1080x",
            "purpose": "list",
            "html": ("<html><title>Just a moment...</title><script>window._cf_chl_opt={cType:'interactive',cRay:'ray-1'};</script></html>"),
            "status": 403,
            "headers": {"cf-mitigated": "challenge", "server": "cloudflare"},
            "final_url": "https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
            "session_state": {"site_state": {"cf_probe_token": "token-1"}},
        }
    )

    assert result["solver_ok"] is False
    assert result["allow_replay"] is False
    assert result["cookies_to_set"] == {}
    assert result["solver_failure_reason"] == "interactive_turnstile_required"


class _CloudflareReplayFetcher:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self._responses = [
            HttpTextResponse(
                status=403,
                final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
                headers={"cf-mitigated": "challenge", "server": "cloudflare"},
                text=("<!doctype html><title>Just a moment...</title><script>window._cf_chl_opt={cType:'interactive',cRay:'ray-1'}</script>"),
                cookies={},
                set_cookie_headers=[],
            ),
            HttpTextResponse(
                status=200,
                final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
                headers={"content-type": "text/html; charset=utf-8"},
                text=(
                    "<html><body><table id='threadlisttableid'>"
                    "<tbody id='normalthread_100'><tr><th>"
                    "<a class='s xst' href='forum.php?mod=viewthread&tid=100'>thread-ok</a>"
                    "</th></tr></tbody></table></body></html>"
                ),
                cookies={},
                set_cookie_headers=[],
            ),
        ]

    async def get_text_response(self, url: str, *, headers=None, cookies=None, timeout=None):  # type: ignore[no-untyped-def]
        self.calls.append({"url": url, "headers": dict(headers or {}), "cookies": dict(cookies or {}), "timeout": timeout})
        return self._responses.pop(0)


@pytest.mark.asyncio
async def test_http_executor_does_not_replay_cloudflare_js_with_preseeded_clearance(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_fetcher = _CloudflareReplayFetcher()
    monkeypatch.setattr("web_access.executors.http_executor.HttpFetcher", lambda **_: fake_fetcher)
    executor = HttpExecutor(base_ctx={"network_user_agent": "UA/1.0"})
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        purpose="list",
        session_key="x1080x:cf-replay",
        timeout_ms=9000,
    )
    session_ctx = SessionContext(
        session_key="x1080x:cf-replay",
        mode="http",
        state={"site_state": {"cf_probe_token": "token-1"}},
    )

    snapshot = await executor.run(request, session_ctx)

    assert snapshot.ok is False
    assert snapshot.page_state != PAGE_STATE_SUCCESS
    assert snapshot.metadata["challenge_kind"] == "cf_js_challenge"
    assert snapshot.metadata["solver_name"] == "cloudflare_js"
    assert snapshot.metadata["solver_ok"] is False
    assert snapshot.metadata["solver_replay_count"] == 0
    assert snapshot.metadata["page_transport_chain"] == ["http"]
    assert snapshot.metadata["solver_failure_reason"] == "interactive_turnstile_required"
    assert len(fake_fetcher.calls) == 1
    assert "cookie_jar" not in session_ctx.state
