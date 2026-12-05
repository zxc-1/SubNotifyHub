"""经 HTTP 代理建 TLS 隧道失败后，连接池槽位必须还回来。

httpcore 1.0.9：CONNECT 返回 2xx 后，如果 TLS 握手失败、超时或请求被取消，隧道连接既不算关闭、也不算过期或空闲，
连接池永远不会回收它。连续失败到 max_connections 次后，这个客户端的所有请求都报 PoolTimeout，只能重启进程。
本机验证后端（走 Surge 的 HTTP 代理）11-08、11-09 各卡死过一次，Telegram 收不到消息 6 小时以上。

这里用本地假代理复现：CONNECT 一律回 200，然后要么立刻断开隧道（握手失败），要么一直不说话（握手超时）。
修好以后，每次失败都应该报真实的连接错误，而不是在槽位用完后变成 PoolTimeout。
"""

from __future__ import annotations

import asyncio
import socket
import socketserver
import threading
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator

import httpx
import pytest
import pytest_asyncio

TARGET = "https://tunnel-target.invalid/ping"
POOL_SIZE = 2
# 每个用例都比连接池多发几次：槽位泄漏时，第 POOL_SIZE + 1 次起就会变成 PoolTimeout
ATTEMPTS = POOL_SIZE + 3
FAST = httpx.Timeout(5.0, connect=0.3, pool=0.3)
# 假代理断开隧道时握手立刻失败，用不着短的 connect 超时。CI 上事件循环（同步用例里是假代理线程）偶尔被 GC 或抢 CPU
# 卡住几百毫秒，connect=0.3 会把本该是 ConnectError 的那次变成 ConnectTimeout（12-05 全量 CI 的 105 次里出过一次）。
# pool 仍是 0.3：槽位漏了的话，第 POOL_SIZE + 1 次很快就报 PoolTimeout。
CLOSE_MODE_TIMEOUT = httpx.Timeout(5.0, pool=0.3)


class _AsyncFakeProxy:
    """CONNECT 一律回 200；mode=close 立刻断开隧道，mode=hang 收下客户端的 TLS 握手但不再回任何字节。"""

    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.connects = 0
        # 收到客户端在隧道里发来的第一个字节（TLS ClientHello）：说明它已经在握手了
        self.handshake_started = asyncio.Event()
        self._writers: list[asyncio.StreamWriter] = []
        self._server: asyncio.base_events.Server | None = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.append(writer)
        try:
            await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, ConnectionError):
            writer.close()
            return
        self.connects += 1
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        if self.mode == "close":
            writer.close()
            return
        try:
            if await reader.read(1):
                self.handshake_started.set()
            await reader.read()
        except ConnectionError:
            return

    async def start(self) -> str:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        return f"http://127.0.0.1:{port}"

    async def stop(self) -> None:
        for writer in self._writers:
            writer.close()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()


@pytest_asyncio.fixture
async def proxy_close() -> AsyncIterator[_AsyncFakeProxy]:
    proxy = _AsyncFakeProxy("close")
    proxy.url = await proxy.start()  # type: ignore[attr-defined]
    try:
        yield proxy
    finally:
        await proxy.stop()


@pytest_asyncio.fixture
async def proxy_hang() -> AsyncIterator[_AsyncFakeProxy]:
    proxy = _AsyncFakeProxy("hang")
    proxy.url = await proxy.start()  # type: ignore[attr-defined]
    try:
        yield proxy
    finally:
        await proxy.stop()


def _async_client(proxy_url: str, timeout: httpx.Timeout = FAST) -> httpx.AsyncClient:
    import core.http.clients  # noqa: F401  导入时装上修复

    return httpx.AsyncClient(proxy=proxy_url, trust_env=False, limits=httpx.Limits(max_connections=POOL_SIZE), timeout=timeout)


async def _outcomes(
    client: httpx.AsyncClient, attempts: int = ATTEMPTS, timeout: httpx.Timeout | None = None, trace: Callable[[str, dict], Awaitable[None]] | None = None
) -> list[str]:
    kwargs: dict = {}
    if timeout is not None:
        kwargs["timeout"] = timeout
    if trace is not None:
        kwargs["extensions"] = {"trace": trace}
    outcomes: list[str] = []
    for _ in range(attempts):
        try:
            await client.get(TARGET, **kwargs)
            outcomes.append("ok")
        except httpx.HTTPError as exc:
            outcomes.append(type(exc).__name__)
    return outcomes


@pytest.mark.asyncio
async def test_tls_failure_after_connect_does_not_use_up_the_pool(proxy_close: _AsyncFakeProxy) -> None:
    async with _async_client(proxy_close.url, timeout=CLOSE_MODE_TIMEOUT) as client:  # type: ignore[attr-defined]
        outcomes = await _outcomes(client)

    assert outcomes == ["ConnectError"] * ATTEMPTS
    # 每次都真的重新建了隧道，而不是被挡在连接池外面
    assert proxy_close.connects == ATTEMPTS


@pytest.mark.asyncio
async def test_tls_handshake_timeout_after_connect_does_not_use_up_the_pool(proxy_hang: _AsyncFakeProxy) -> None:
    reached_proxy: list[str] = []

    async def trace(event: str, info: dict) -> None:
        if event == "connection.connect_tcp.complete":
            reached_proxy.append(event)

    async with _async_client(proxy_hang.url) as client:  # type: ignore[attr-defined]
        outcomes = await _outcomes(client, trace=trace)

    assert outcomes == ["ConnectTimeout"] * ATTEMPTS
    # connect=0.3 也管连上代理这一步：事件循环恰好在这里卡住 0.3 秒以上时，这次还没发 CONNECT 就超时，结果同样是 ConnectTimeout。
    # 所以按 httpcore 的 trace 数连上代理的次数：连上的每一次都发了 CONNECT
    assert proxy_hang.connects == len(reached_proxy)
    # 至少 POOL_SIZE + 1 次走到了握手：握手超时漏掉槽位的话，后面那次一定报 PoolTimeout
    assert len(reached_proxy) >= POOL_SIZE + 1


@pytest.mark.asyncio
async def test_request_cancelled_during_tls_handshake_gives_its_slot_back(proxy_hang: _AsyncFakeProxy) -> None:
    # 外层 wait_for 超时、关停时取消任务：握手做到一半被取消，也不能把槽位带走
    async with _async_client(proxy_hang.url) as client:  # type: ignore[attr-defined]
        for _ in range(POOL_SIZE + 1):
            proxy_hang.handshake_started.clear()
            task = asyncio.create_task(client.get(TARGET, timeout=httpx.Timeout(30.0, pool=0.3)))
            await asyncio.wait_for(proxy_hang.handshake_started.wait(), timeout=5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        outcomes = await _outcomes(client, attempts=1)

    assert outcomes == ["ConnectTimeout"]


@pytest.mark.asyncio
async def test_tunnel_is_closed_even_when_cancellation_keeps_coming(proxy_hang: _AsyncFakeProxy) -> None:
    # anyio 的取消作用域在每个 await 上都会再取消一次：关连接这一步要挡住取消，不然关到一半又被打断，槽位照样漏
    import anyio

    async def _cancel_once_handshaking(scope: anyio.CancelScope) -> None:
        await proxy_hang.handshake_started.wait()
        scope.cancel()

    async with _async_client(proxy_hang.url) as client:  # type: ignore[attr-defined]
        for _ in range(POOL_SIZE + 1):
            proxy_hang.handshake_started.clear()
            with anyio.CancelScope() as scope:
                canceller = asyncio.create_task(_cancel_once_handshaking(scope))
                await client.get(TARGET, timeout=httpx.Timeout(30.0, pool=0.3))
            await canceller
            assert scope.cancelled_caught

        outcomes = await _outcomes(client, attempts=1)

    assert outcomes == ["ConnectTimeout"]


@pytest.mark.asyncio
async def test_shared_client_keeps_working_after_more_tunnel_failures_than_its_pool_size(proxy_close: _AsyncFakeProxy, monkeypatch: pytest.MonkeyPatch) -> None:
    # 生产里的共享客户端：代理来自环境变量（HTTPS_PROXY），连接池 100
    from core.http import clients

    for name in ("NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", proxy_close.url)  # type: ignore[attr-defined]
    client = clients._make_client()
    try:
        pool_size = client._transport_for_url(httpx.URL(TARGET))._pool._max_connections  # type: ignore[attr-defined]
        outcomes = await _outcomes(client, attempts=pool_size + 5, timeout=CLOSE_MODE_TIMEOUT)
    finally:
        await client.aclose()

    assert pool_size == 100
    assert set(outcomes) == {"ConnectError"}


class _SyncFakeProxy(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


class _SyncCloseHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            data += chunk
        self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        self.request.shutdown(socket.SHUT_RDWR)


@pytest.fixture
def sync_proxy_close() -> Iterator[str]:
    server = _SyncFakeProxy(("127.0.0.1", 0), _SyncCloseHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_sync_client_tls_failure_after_connect_does_not_use_up_the_pool(sync_proxy_close: str) -> None:
    # 同步客户端（HDHive 等）走同一套连接池逻辑
    import core.http.clients  # noqa: F401  导入时装上修复

    outcomes: list[str] = []
    with httpx.Client(proxy=sync_proxy_close, trust_env=False, limits=httpx.Limits(max_connections=POOL_SIZE), timeout=CLOSE_MODE_TIMEOUT) as client:
        for _ in range(ATTEMPTS):
            try:
                client.get(TARGET)
                outcomes.append("ok")
            except httpx.HTTPError as exc:
                outcomes.append(type(exc).__name__)

    assert outcomes == ["ConnectError"] * ATTEMPTS


# ---- 修补本身：只关没建好的隧道，装一次，装不上要告警 ----


class _FakeProxyConnection:
    def __init__(self) -> None:
        self.closed = 0

    async def aclose(self) -> None:
        self.closed += 1

    def close(self) -> None:
        self.closed += 1


class _FakeTunnel:
    def __init__(self, *, connected: bool | None) -> None:
        if connected is not None:
            self._connected = connected
        self._connection = _FakeProxyConnection()


async def _failing_async(self: object, request: object) -> object:
    raise httpx.ReadTimeout("对方不回话")


def _failing_sync(self: object, request: object) -> object:
    raise httpx.ReadTimeout("对方不回话")


@pytest.mark.asyncio
@pytest.mark.parametrize(("connected", "expected_closes"), [(False, 1), (True, 0), (None, 0)])
async def test_async_wrapper_closes_only_a_tunnel_that_never_finished(connected: bool | None, expected_closes: int) -> None:
    # 隧道已经建好（或认不出状态）时出错交给 httpcore 自己处理：不能把正在用的连接关掉
    from core.http import proxy_tunnel_fix

    tunnel = _FakeTunnel(connected=connected)
    with pytest.raises(httpx.ReadTimeout):
        await proxy_tunnel_fix._wrap_async(_failing_async)(tunnel, object())

    assert tunnel._connection.closed == expected_closes


@pytest.mark.parametrize(("connected", "expected_closes"), [(False, 1), (True, 0), (None, 0)])
def test_sync_wrapper_closes_only_a_tunnel_that_never_finished(connected: bool | None, expected_closes: int) -> None:
    from core.http import proxy_tunnel_fix

    tunnel = _FakeTunnel(connected=connected)
    with pytest.raises(httpx.ReadTimeout):
        proxy_tunnel_fix._wrap_sync(_failing_sync)(tunnel, object())

    assert tunnel._connection.closed == expected_closes


@pytest.mark.asyncio
async def test_original_error_survives_a_failed_close(monkeypatch: pytest.MonkeyPatch) -> None:
    # 关连接也失败时，调用方看到的仍是原来的错误，另记一条告警
    from core.http import proxy_tunnel_fix

    warned: list[str] = []
    monkeypatch.setattr(proxy_tunnel_fix.biz, "warn_once", lambda message, **_kw: warned.append(message))

    class _BrokenConnection:
        async def aclose(self) -> None:
            raise OSError("socket already gone")

    tunnel = _FakeTunnel(connected=False)
    tunnel._connection = _BrokenConnection()  # type: ignore[assignment]
    with pytest.raises(httpx.ReadTimeout):
        await proxy_tunnel_fix._wrap_async(_failing_async)(tunnel, object())

    assert len(warned) == 1 and "关闭没建好的代理隧道失败" in warned[0]


def test_install_patches_both_tunnel_classes_exactly_once() -> None:
    from httpcore._async.http_proxy import AsyncTunnelHTTPConnection
    from httpcore._sync.http_proxy import TunnelHTTPConnection

    from core.http import proxy_tunnel_fix

    assert proxy_tunnel_fix.install() is True
    async_handler = AsyncTunnelHTTPConnection.handle_async_request
    sync_handler = TunnelHTTPConnection.handle_request

    assert proxy_tunnel_fix.install() is True
    assert AsyncTunnelHTTPConnection.handle_async_request is async_handler
    assert TunnelHTTPConnection.handle_request is sync_handler
    assert getattr(async_handler, proxy_tunnel_fix._MARK) and getattr(sync_handler, proxy_tunnel_fix._MARK)


def test_install_warns_instead_of_crashing_when_httpcore_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    from core.http import proxy_tunnel_fix

    warned: list[str] = []
    monkeypatch.setattr(proxy_tunnel_fix.biz, "warn", lambda message, **_kw: warned.append(message))
    monkeypatch.setitem(sys.modules, "httpcore._async.http_proxy", types.ModuleType("httpcore._async.http_proxy"))

    assert proxy_tunnel_fix.install() is False
    assert len(warned) == 1 and "代理隧道连接池修补没装上" in warned[0]
