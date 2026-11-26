"""MediaHelp 探活：重试照旧但不刷「HTTP 请求重试」告警，失败和恢复各记一条日志，请求指标照记。

开发机上 MEDIAHELP_BASE 填的是 Docker 容器名，宿主机解析不了，系统代理连不上就自己回 503。
探活每分钟一次，以前每次重试 3 遍，每分钟留下两条「HTTP 请求重试」告警。
重试本身要留着：生产上偶发一次 503 / 超时，靠它才不会让服务卡变红一轮、多记一对失败 / 恢复日志。
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Callable, Sequence

import httpx
import pytest

import core.http.clients as http_clients
import core.http.retry as http_retry
import core.services.dashboard_health as dashboard_health
import forward_bridge.config as fb_config
import forward_bridge.http_client as fb_http_client
from core.metrics import metrics

PROBE_PATH = "/api/v1/subscription/config/defaults"
# 和业务请求（mh_request_json）一样，默认最多 3 次
ATTEMPTS = 3

Handler = Callable[[httpx.Request], httpx.Response]


def _proxy_503(request: httpx.Request) -> httpx.Response:
    # 和开发机上的真实情况一样：系统代理连不上目标，自己回一个 503 错误页
    return httpx.Response(503, text="<html><title>Connection Closed</title></html>", request=request)


def _read_timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("timed out", request=request)


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"ok": True}, request=request)


def _unauthorized(request: httpx.Request) -> httpx.Response:
    return httpx.Response(401, json={"detail": "Not authenticated"}, request=request)


def _probe(monkeypatch: pytest.MonkeyPatch, handlers: Sequence[Handler]) -> tuple[tuple[bool, str, int], list[str]]:
    """依次用 handlers 应答每次请求（用完后一直用最后一个），返回探活结果和发出的请求路径。"""
    sent: list[str] = []

    def _respond(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path)
        return handlers[min(len(sent), len(handlers)) - 1](request)

    async def _no_wait(_delay: float) -> None:
        return None

    # 只替换网络和等待时间：进程共享的 httpx 客户端换成本地 MockTransport、重试间隔不真等，
    # 探活走的其余代码（重试、日志、指标）都是真的
    monkeypatch.setattr(http_clients, "_make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(_respond)))
    monkeypatch.setattr(http_retry.asyncio, "sleep", _no_wait)
    monkeypatch.setattr(fb_config, "get_mediahelp_base", lambda: "http://mediahelp")
    monkeypatch.setattr(fb_http_client, "have_token", lambda: True)

    async def _run() -> tuple[bool, str, int]:
        try:
            return await dashboard_health._check_mediahelp()
        finally:
            await http_clients.close_http_client()

    return asyncio.run(_run()), sent


def _http_retry_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING and "HTTP 请求" in r.getMessage()]


@pytest.mark.parametrize(
    ("handler", "expected_error"),
    [(_proxy_503, "HTTP 503"), (_read_timeout, "ReadTimeout:timed out")],
    ids=["proxy-503", "read-timeout"],
)
def test_unreachable_mediahelp_probe_retries_without_retry_warnings(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    handler: Handler,
    expected_error: str,
) -> None:
    caplog.set_level(logging.INFO)

    (ok, error, _latency_ms), sent = _probe(monkeypatch, [handler])

    assert (ok, error) == (False, expected_error)
    # 重试次数和业务请求一样，只是每次重试、最终失败都不再记告警
    assert sent == [PROBE_PATH] * ATTEMPTS
    assert _http_retry_warnings(caplog) == []


@pytest.mark.parametrize("first", [_proxy_503, _read_timeout], ids=["proxy-503", "read-timeout"])
def test_one_off_mediahelp_failure_is_absorbed_by_retry(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, first: Handler) -> None:
    caplog.set_level(logging.INFO)

    (ok, error, _latency_ms), sent = _probe(monkeypatch, [first, _ok])

    # 生产上偶发一次 503 / 超时：重试一次就好了，服务卡保持正常，日志里不留东西
    assert (ok, error) == (True, "")
    assert sent == [PROBE_PATH, PROBE_PATH]
    assert _http_retry_warnings(caplog) == []


def test_unauthorized_mediahelp_probe_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    (ok, error, _latency_ms), sent = _probe(monkeypatch, [_unauthorized])

    # 令牌失效重试也没用；探活也不自动重新登录，交给服务卡显示 unauthorized
    assert (ok, error) == (False, "unauthorized")
    assert sent == [PROBE_PATH]


def _mediahelp_request_metrics() -> dict[str, float]:
    snapshot = metrics.snapshot()
    observed = snapshot["hists"].get('external_request_ms{service="mediahelp"}') or {}
    return {
        "success": snapshot["counters"].get('external_success_total{service="mediahelp"}', 0),
        "error_503": snapshot["counters"].get('external_error_total{service="mediahelp",status="503"}', 0),
        "observed": observed.get("count", 0.0),
    }


@pytest.mark.parametrize(
    ("handlers", "expected_delta"),
    [
        ([_proxy_503], {"success": 0, "error_503": 1, "observed": 1}),
        ([_proxy_503, _ok], {"success": 1, "error_503": 0, "observed": 1}),
    ],
    ids=["outage", "one-off-503"],
)
def test_mediahelp_probe_counts_in_external_request_metrics(
    monkeypatch: pytest.MonkeyPatch,
    handlers: list[Handler],
    expected_delta: dict[str, float],
) -> None:
    before = _mediahelp_request_metrics()

    _probe(monkeypatch, handlers)

    after = _mediahelp_request_metrics()
    # /metrics 的 external_*{service="mediahelp"} 照旧包含探活：和业务请求一样一次调用记一次、按最终状态码记
    assert {name: after[name] - before[name] for name in after} == expected_delta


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
