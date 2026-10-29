"""CD2 连通性测试与 CloudAPI 登录：对着进程内的假 CD2 gRPC 服务端跑真实 RPC。"""

from __future__ import annotations

import asyncio
import socket
import time
from concurrent import futures
from typing import Any

import grpc
import pytest
from clouddrive.proto import CloudDrive_pb2 as pb2
from clouddrive.proto import CloudDrive_pb2_grpc as pb2_grpc

from integrations import cd2_transport
from integrations.cd2_client import Cd2Client, Cd2Config, Cd2Error


class _FakeCd2(pb2_grpc.CloudDriveFileSrvServicer):
    """只实现连通性测试/登录会用到的 RPC；其余保持 UNIMPLEMENTED。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.token = "good-token"
        self.login_ok = True
        self.login_delay = 0.0
        self.list_delay = 0.0

    def GetToken(self, request: Any, context: Any) -> Any:
        self.calls.append(("GetToken", request.userName))
        if self.login_delay:
            time.sleep(self.login_delay)
        if not self.login_ok:
            return pb2.JWTToken(success=False, errorMessage="用户名或密码错误")
        return pb2.JWTToken(success=True, token=self.token)

    def GetSubFiles(self, request: Any, context: Any) -> Any:
        self.calls.append(("GetSubFiles", request.path))
        if self.list_delay:
            time.sleep(self.list_delay)
        auth = dict(context.invocation_metadata()).get("authorization", "")
        if auth != f"Bearer {self.token}":
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "invalid token")
        yield pb2.SubFilesReply(subFiles=[pb2.CloudDriveFile(name="a.mkv", fullPathName=f"{request.path}/a.mkv")])


@pytest.fixture
def fake_cd2():
    servicer = _FakeCd2()
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
    pb2_grpc.add_CloudDriveFileSrvServicer_to_server(servicer, server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    try:
        yield servicer, f"127.0.0.1:{port}"
    finally:
        server.stop(0)


def _grpc_cfg(addr: str, *, token: str = "good-token", default_dir: str = "") -> Cd2Config:
    return Cd2Config(mode="grpc", base_url="", grpc_addr=addr, token=token, default_dir=default_dir)


def _cloudapi_cfg(addr: str, *, default_dir: str = "") -> Cd2Config:
    return Cd2Config(mode="cloudapi", base_url=f"http://{addr}", username="admin", password="pw", default_dir=default_dir)


async def _verify(cfg: Cd2Config) -> dict[str, Any]:
    cli = Cd2Client(cfg)
    try:
        return await cli.verify()
    finally:
        await cli.aclose()


def _unused_local_addr() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return f"127.0.0.1:{sock.getsockname()[1]}"


@pytest.mark.asyncio
async def test_grpc_verify_sends_rpc_and_rejects_bad_token(fake_cd2) -> None:
    servicer, addr = fake_cd2

    with pytest.raises(Cd2Error, match="Token"):
        await _verify(_grpc_cfg(addr, token="wrong-token"))

    assert servicer.calls == [("GetSubFiles", "/")]


@pytest.mark.asyncio
async def test_grpc_verify_lists_default_dir_when_configured(fake_cd2) -> None:
    servicer, addr = fake_cd2

    out = await _verify(_grpc_cfg(addr, default_dir="/downloads/"))

    assert out == {"ok": True, "path": "/downloads"}
    assert servicer.calls == [("GetSubFiles", "/downloads")]


@pytest.mark.asyncio
async def test_grpc_verify_reports_unreachable_address() -> None:
    with pytest.raises(Cd2Error, match="连不上"):
        await _verify(_grpc_cfg(_unused_local_addr()))


@pytest.mark.asyncio
async def test_grpc_verify_times_out_on_slow_server(fake_cd2, monkeypatch: pytest.MonkeyPatch) -> None:
    servicer, addr = fake_cd2
    servicer.list_delay = 1.0
    monkeypatch.setattr(cd2_transport, "PROBE_TIMEOUT_SEC", 0.2)

    with pytest.raises(Cd2Error, match="超时"):
        await _verify(_grpc_cfg(addr))


@pytest.mark.asyncio
async def test_cloudapi_verify_logs_in_then_lists_root(fake_cd2) -> None:
    servicer, addr = fake_cd2

    out = await _verify(_cloudapi_cfg(addr))

    assert out == {"ok": True, "path": "/"}
    assert servicer.calls == [("GetToken", "admin"), ("GetSubFiles", "/")]


@pytest.mark.asyncio
async def test_cloudapi_rejected_login_fails_with_server_message(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.login_ok = False

    with pytest.raises(Cd2Error, match="用户名或密码错误"):
        await _verify(_cloudapi_cfg(addr))

    assert servicer.calls == [("GetToken", "admin")]


@pytest.mark.asyncio
async def test_cloudapi_login_does_not_block_event_loop(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.login_delay = 0.5
    ticks = 0

    async def _ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    ticker = asyncio.create_task(_ticker())
    try:
        await _verify(_cloudapi_cfg(addr))
    finally:
        ticker.cancel()

    assert ticks >= 10


@pytest.mark.asyncio
async def test_cloudapi_login_times_out(fake_cd2, monkeypatch: pytest.MonkeyPatch) -> None:
    servicer, addr = fake_cd2
    servicer.login_delay = 1.0
    monkeypatch.setattr(cd2_transport, "LOGIN_TIMEOUT_SEC", 0.2)

    with pytest.raises(Cd2Error, match="超时"):
        await _verify(_cloudapi_cfg(addr))


@pytest.mark.asyncio
async def test_cloudapi_submit_stops_at_rejected_login(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.login_ok = False
    cli = Cd2Client(_cloudapi_cfg(addr))
    try:
        with pytest.raises(Cd2Error, match="用户名或密码错误"):
            await cli.add_offline("magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567", "/dl", "t")
    finally:
        await cli.aclose()

    assert servicer.calls == [("GetToken", "admin")]


@pytest.mark.asyncio
async def test_cloudapi_poll_stops_at_rejected_login(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.login_ok = False
    cli = Cd2Client(_cloudapi_cfg(addr))
    try:
        with pytest.raises(Cd2Error, match="用户名或密码错误"):
            await cli.get_download_task("task-1")
    finally:
        await cli.aclose()

    assert servicer.calls == [("GetToken", "admin")]
