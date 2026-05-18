from __future__ import annotations

import pytest

from crawler.fetchers.http import HttpTextResponse
from web_access.constants import HTTP_MODE, PAGE_STATE_SUCCESS
from web_access.executors.http_executor import HttpExecutor
from web_access.gateway import PageGateway
from web_access.models import AccessPolicy, PageRequest, PageSnapshot
from web_access.sessions import SessionContext


class _ReplayAwareFetcher:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self._responses = [
            HttpTextResponse(
                status=200,
                final_url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
                headers={"content-type": "text/html; charset=utf-8"},
                text=(
                    "<html><head><title>SEHUATANG.ORG</title><script src='static/safe/js/web.js'></script></head>"
                    "<body><script>var safeid='abc123';</script>"
                    "<a class='enter-btn'>满18岁，请点此进入</a>"
                    "<script src='/cdn-cgi/challenge-platform/scripts/jsd/main.js'></script></body></html>"
                ),
                cookies={},
                set_cookie_headers=[],
            ),
            HttpTextResponse(
                status=200,
                final_url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
                headers={"content-type": "text/html; charset=utf-8"},
                text=(
                    "<html><body><table id='threadlisttableid'>"
                    "<tbody id='normalthread_100'><tr><td>"
                    "<a class='s xst' href='forum.php?mod=viewthread&tid=100'>thread-ok</a>"
                    "</td></tr></tbody></table></body></html>"
                ),
                cookies={"_safe": "abc123"},
                set_cookie_headers=["_safe=abc123; Path=/"],
            ),
        ]

    async def get_text_response(self, url: str, *, headers=None, cookies=None, timeout=None):  # type: ignore[no-untyped-def]
        self.calls.append(
            {
                "url": url,
                "headers": dict(headers or {}),
                "cookies": dict(cookies or {}),
                "timeout": timeout,
            }
        )
        return self._responses.pop(0)


@pytest.mark.asyncio
async def test_http_executor_replays_safe_gate_once_and_updates_session_state(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_fetcher = _ReplayAwareFetcher()
    monkeypatch.setattr("web_access.executors.http_executor.HttpFetcher", lambda **_: fake_fetcher)

    executor = HttpExecutor(base_ctx={"network_user_agent": "UA/1.0"})
    request = PageRequest(
        source="sehuatang",
        url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        purpose="list",
        referer="https://sehuatang.org/forum.php",
        wait_selector="tbody[id^='normalthread_']",
        timeout_ms=9000,
    )
    session_ctx = SessionContext(session_key="sehuatang:http-replay", mode="http")

    snapshot = await executor.run(request, session_ctx)

    assert snapshot.ok is True
    assert snapshot.page_state == PAGE_STATE_SUCCESS
    assert snapshot.metadata["http_retry_count"] == 1
    assert snapshot.metadata["safe_gate_resolved"] is True
    assert snapshot.metadata["challenge_kind"] == "sehuatang_safe_gate"
    assert snapshot.metadata["page_transport_chain"] == ["http", "http_replay"]
    assert snapshot.metadata["stealth_attempt_count"] == 0
    assert session_ctx.state["safeid"] == "abc123"
    assert session_ctx.state["site_state"] == {"safeid": "abc123"}
    assert session_ctx.state["cookie_jar"] == {"_safe": "abc123"}
    assert fake_fetcher.calls == [
        {
            "url": request.url,
            "headers": {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
                "Upgrade-Insecure-Requests": "1",
                "Referer": "https://sehuatang.org/forum.php",
            },
            "cookies": {},
            "timeout": 9.0,
        },
        {
            "url": request.url,
            "headers": {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
                "Upgrade-Insecure-Requests": "1",
                "Referer": "https://sehuatang.org/forum.php",
            },
            "cookies": {"_safe": "abc123"},
            "timeout": 9.0,
        },
    ]


class _FakePolicyResolver:
    def __init__(self, policy: AccessPolicy) -> None:
        self._policy = policy

    def resolve_policy(self, request: PageRequest) -> AccessPolicy:
        return self._policy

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


def _policy(*, primary_mode: str, allow_stealth_fallback: bool = True) -> AccessPolicy:
    return AccessPolicy(
        name="sehuatang-protected",
        primary_mode=primary_mode,
        allow_stealth_fallback=allow_stealth_fallback,
        timeout_ms=15000,
        use_session=True,
        session_required=False,
        cache_ttl_sec=0,
        cache_failure_ttl_sec=0,
        stealth_backend="cloakbrowser",
        allowed_stealth_backends=("cloakbrowser",),
    )


class _HttpThenStealthExecutor:
    def __init__(self, *, http_snapshot: PageSnapshot, stealth_snapshot: PageSnapshot) -> None:
        self.calls: list[dict[str, object]] = []
        self.http_snapshot = http_snapshot
        self.stealth_snapshot = stealth_snapshot

    async def run(self, mode: str, request: PageRequest, session_ctx, policy: AccessPolicy) -> PageSnapshot:  # type: ignore[no-untyped-def]
        del policy
        self.calls.append({"mode": mode, "session_key": session_ctx.session_key, "reused": session_ctx.reused})
        if mode == HTTP_MODE:
            return self.http_snapshot
        return self.stealth_snapshot


@pytest.mark.asyncio
async def test_gateway_only_falls_back_after_http_retry_exhausted() -> None:
    http_snapshot = PageSnapshot(
        ok=False,
        url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        final_url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        mode=HTTP_MODE,
        status=200,
        html="<html><body>safe gate</body></html>",
        text="safe gate",
        title="SEHUATANG.ORG",
        metadata={
            "transport_ok": False,
            "challenge_kind": "sehuatang_safe_gate",
            "http_retry_count": 0,
            "http_retry_exhausted": False,
            "page_transport_chain": ["http"],
            "stealth_attempt_count": 0,
        },
        errors=[],
        page_state="challenge",
    )
    stealth_snapshot = PageSnapshot(
        ok=True,
        url=http_snapshot.url,
        final_url=http_snapshot.final_url,
        mode="stealth",
        status=200,
        html="<html><body>ok</body></html>",
        text="ok",
        title="OK",
        metadata={"transport_ok": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    executor = _HttpThenStealthExecutor(http_snapshot=http_snapshot, stealth_snapshot=stealth_snapshot)
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE)),
        executor_manager=executor,  # type: ignore[arg-type]
    )

    snapshot = await gateway.open(
        PageRequest(
            source="sehuatang",
            url=http_snapshot.url,
            purpose="list",
            session_key="sehuatang:list",
            wait_selector="tbody[id^='normalthread_']",
        )
    )

    assert snapshot.ok is False
    assert snapshot.mode == HTTP_MODE
    assert [call["mode"] for call in executor.calls] == [HTTP_MODE]


@pytest.mark.asyncio
async def test_gateway_page_transport_chain_matches_http_replay_success_sequence() -> None:
    http_snapshot = PageSnapshot(
        ok=True,
        url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        final_url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        mode=HTTP_MODE,
        status=200,
        html="<html><body><table id='threadlisttableid'><tbody id='normalthread_100'></tbody></table></body></html>",
        text="thread-ok",
        title="Forum",
        metadata={
            "transport_ok": True,
            "challenge_kind": "sehuatang_safe_gate",
            "http_retry_count": 1,
            "http_retry_exhausted": False,
            "page_transport_chain": ["http", "http_replay"],
            "stealth_attempt_count": 0,
            "safe_gate_resolved": True,
        },
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    stealth_snapshot = PageSnapshot(
        ok=True,
        url=http_snapshot.url,
        final_url=http_snapshot.final_url,
        mode="stealth",
        status=200,
        html="<html><body>ok</body></html>",
        text="ok",
        title="OK",
        metadata={"transport_ok": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    executor = _HttpThenStealthExecutor(http_snapshot=http_snapshot, stealth_snapshot=stealth_snapshot)
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE)),
        executor_manager=executor,  # type: ignore[arg-type]
    )

    snapshot = await gateway.open(
        PageRequest(
            source="sehuatang",
            url=http_snapshot.url,
            purpose="list",
            session_key="sehuatang:list-success",
            wait_selector="tbody[id^='normalthread_']",
        )
    )

    assert snapshot.ok is True
    assert snapshot.metadata["page_transport_chain"] == ["http", "http_replay"]
    assert snapshot.metadata["http_retry_count"] == 1
    assert snapshot.metadata["stealth_attempt_count"] == 0
    assert [call["mode"] for call in executor.calls] == [HTTP_MODE]


@pytest.mark.asyncio
async def test_gateway_page_transport_chain_matches_http_replay_then_stealth_sequence() -> None:
    http_snapshot = PageSnapshot(
        ok=False,
        url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        final_url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        mode=HTTP_MODE,
        status=200,
        html="<html><body>safe gate still blocked</body></html>",
        text="safe gate still blocked",
        title="SEHUATANG.ORG",
        metadata={
            "transport_ok": False,
            "challenge_kind": "sehuatang_safe_gate",
            "http_retry_count": 1,
            "http_retry_exhausted": True,
            "page_transport_chain": ["http", "http_replay"],
            "stealth_attempt_count": 0,
            "safe_gate_resolved": False,
        },
        errors=[],
        page_state="challenge",
    )
    stealth_snapshot = PageSnapshot(
        ok=True,
        url=http_snapshot.url,
        final_url=http_snapshot.final_url,
        mode="stealth",
        status=200,
        html=(
            "<html><body><table id='threadlisttableid'>"
            "<tbody id='normalthread_100'><tr><td>"
            "<a class='s xst' href='forum.php?mod=viewthread&tid=100'>thread-ok</a>"
            "</td></tr></tbody></table></body></html>"
        ),
        text="ok",
        title="OK",
        metadata={"transport_ok": True},
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )
    executor = _HttpThenStealthExecutor(http_snapshot=http_snapshot, stealth_snapshot=stealth_snapshot)
    gateway = PageGateway(
        base_ctx={"network_timeout_s": 25},
        policy_resolver=_FakePolicyResolver(_policy(primary_mode=HTTP_MODE)),
        executor_manager=executor,  # type: ignore[arg-type]
    )

    snapshot = await gateway.open(
        PageRequest(
            source="sehuatang",
            url=http_snapshot.url,
            purpose="list",
            session_key="sehuatang:list-fallback",
            wait_selector="tbody[id^='normalthread_']",
        )
    )

    assert snapshot.ok is True
    assert snapshot.mode == "stealth"
    assert snapshot.metadata["page_transport_chain"] == ["http", "http_replay", "stealth"]
    assert snapshot.metadata["http_retry_count"] == 1
    assert snapshot.metadata["stealth_attempt_count"] == 1
    assert [call["mode"] for call in executor.calls] == [HTTP_MODE, "stealth"]


class _NoSafeIdFetcher:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def get_text_response(self, url: str, *, headers=None, cookies=None, timeout=None):  # type: ignore[no-untyped-def]
        self.calls.append(
            {
                "url": url,
                "headers": dict(headers or {}),
                "cookies": dict(cookies or {}),
                "timeout": timeout,
            }
        )
        return HttpTextResponse(
            status=200,
            final_url=url,
            headers={"content-type": "text/html; charset=utf-8"},
            text=(
                "<html><head><title>SEHUATANG.ORG</title><script src='static/safe/js/web.js'></script></head>"
                "<body><a class='enter-btn'>满18岁，请点此进入</a>"
                "<script src='/cdn-cgi/challenge-platform/scripts/jsd/main.js'></script></body></html>"
            ),
            cookies={},
            set_cookie_headers=[],
        )


@pytest.mark.asyncio
async def test_http_executor_marks_safe_gate_without_safeid_as_http_replay_exhausted(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_fetcher = _NoSafeIdFetcher()
    monkeypatch.setattr("web_access.executors.http_executor.HttpFetcher", lambda **_: fake_fetcher)

    executor = HttpExecutor(base_ctx={"network_user_agent": "UA/1.0"})
    request = PageRequest(
        source="sehuatang",
        url="https://sehuatang.org/forum.php?mod=forumdisplay&fid=2&page=1",
        purpose="list",
        referer="https://sehuatang.org/forum.php",
        wait_selector="tbody[id^='normalthread_']",
        timeout_ms=9000,
    )
    session_ctx = SessionContext(session_key="sehuatang:http-no-safeid", mode="http")

    snapshot = await executor.run(request, session_ctx)

    assert snapshot.ok is False
    assert snapshot.metadata["challenge_kind"] == "sehuatang_safe_gate"
    assert snapshot.metadata["http_retry_count"] == 0
    assert snapshot.metadata["http_retry_exhausted"] is True
    assert snapshot.metadata["page_transport_chain"] == ["http"]
    assert session_ctx.state.get("safeid") is None
    assert session_ctx.state.get("site_state") is None
    assert fake_fetcher.calls == [
        {
            "url": request.url,
            "headers": {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
                "Upgrade-Insecure-Requests": "1",
                "Referer": "https://sehuatang.org/forum.php",
            },
            "cookies": {},
            "timeout": 9.0,
        }
    ]
