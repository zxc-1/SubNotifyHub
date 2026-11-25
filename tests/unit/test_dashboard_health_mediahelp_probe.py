"""MediaHelp 探活：目标不可达时只发一次请求、不刷重试告警；失败和恢复各记一条日志。

开发机上 MEDIAHELP_BASE 填的是 Docker 容器名，宿主机解析不了，系统代理连不上就自己回 503。
探活每分钟一次，以前每次重试 3 遍，每分钟留下两条「HTTP 请求重试」告警。
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Callable

import httpx
import pytest

import core.http.clients as http_clients
import core.services.dashboard_health as dashboard_health
import forward_bridge.config as fb_config
import forward_bridge.http_client as fb_http_client

PROBE_PATH = "/api/v1/subscription/config/defaults"


def _proxy_503(request: httpx.Request) -> httpx.Response:
    # 和开发机上的真实情况一样：系统代理连不上目标，自己回一个 503 错误页
    return httpx.Response(503, text="<html><title>Connection Closed</title></html>", request=request)


def _read_timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("timed out", request=request)


def _probe_once(monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]) -> tuple[tuple[bool, str, int], list[str]]:
    sent: list[str] = []

    def _record(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path)
        return handler(request)

    # 只替换网络：进程共享的 httpx 客户端换成本地 MockTransport，探活走的其余代码都是真的
    monkeypatch.setattr(http_clients, "_make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(_record)))
    monkeypatch.setattr(fb_config, "get_mediahelp_base", lambda: "http://mediahelp")
    monkeypatch.setattr(fb_http_client, "have_token", lambda: True)

    async def _run() -> tuple[bool, str, int]:
        try:
            return await dashboard_health._check_mediahelp()
        finally:
            await http_clients.close_http_client()

    return asyncio.run(_run()), sent


@pytest.mark.parametrize(
    ("handler", "expected_error"),
    [(_proxy_503, "HTTP 503"), (_read_timeout, "ReadTimeout:timed out")],
    ids=["proxy-503", "read-timeout"],
)
def test_unreachable_mediahelp_probe_sends_one_request_without_retry_warnings(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    handler: Callable[[httpx.Request], httpx.Response],
    expected_error: str,
) -> None:
    caplog.set_level(logging.INFO)

    (ok, error, _latency_ms), sent = _probe_once(monkeypatch, handler)

    assert (ok, error) == (False, expected_error)
    # 探活每分钟本来就会再查一次，不该在一次探活里重试
    assert sent == [PROBE_PATH]
    retry_logs = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING and "HTTP 请求重试" in r.getMessage()]
    assert retry_logs == []


def _scripted_mediahelp(monkeypatch: pytest.MonkeyPatch, results: list[tuple[bool, str, int]]) -> None:
    pending = list(results)

    async def _check_mediahelp() -> tuple[bool, str, int]:
        return pending.pop(0)

    async def _not_configured() -> tuple[bool, str, int]:
        return False, "not_configured", 0

    monkeypatch.setattr(dashboard_health, "_check_mediahelp", _check_mediahelp)
    for name in ("_check_emby", "_check_telegram", "_check_cloud115"):
        monkeypatch.setattr(dashboard_health, name, _not_configured)
    monkeypatch.setattr(
        dashboard_health,
        "get_settings",
        lambda: SimpleNamespace(EMBY_BASE_URL="", EMBY_API_KEY="", TG_BOT_TOKEN="", CLOUD115_COOKIE=""),
    )


def _mediahelp_logs(caplog: pytest.LogCaptureFixture) -> list[tuple[int, str]]:
    return [(r.levelno, r.getMessage()) for r in caplog.records if r.name == dashboard_health.__name__ and "MediaHelp 探活" in r.getMessage()]


def test_mediahelp_probe_logs_once_per_outage_and_once_on_recovery(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    fail = (False, "HTTP 503", 300)
    _scripted_mediahelp(monkeypatch, [fail, fail, fail, (True, "", 20), fail])
    caplog.set_level(logging.INFO, logger=dashboard_health.__name__)
    app = SimpleNamespace(state=SimpleNamespace())

    async def _cycles(count: int) -> None:
        for _ in range(count):
            await dashboard_health.run_once(app, emit_ws=False)

    asyncio.run(_cycles(3))
    logs = _mediahelp_logs(caplog)
    assert len(logs) == 1, logs
    assert logs[0][0] == logging.WARNING
    assert "MediaHelp 探活失败" in logs[0][1] and "HTTP 503" in logs[0][1]
    assert app.state.dashboard_health["services"]["mediahelp"]["fail_count"] == 3

    asyncio.run(_cycles(1))
    logs = _mediahelp_logs(caplog)
    assert len(logs) == 2, logs
    assert logs[1][0] == logging.INFO
    assert "MediaHelp 探活恢复" in logs[1][1] and "连续失败 3 次" in logs[1][1]

    # 恢复后再挂是新一次故障，要再提示
    asyncio.run(_cycles(1))
    logs = _mediahelp_logs(caplog)
    assert len(logs) == 3, logs
    assert logs[2][0] == logging.WARNING and "MediaHelp 探活失败" in logs[2][1]
