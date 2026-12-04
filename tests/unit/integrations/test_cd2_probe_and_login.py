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
        # None：任何目录都在；给了集合：不在里面的目录按真实 CD2 回 NOT_FOUND
        self.existing_dirs: set[str] | None = None
        self.fail_paths: dict[str, grpc.StatusCode] = {}
        # None：看到的是 CD2 真根目录；(目录名, 所在网盘)：API Token 设了根目录，"/" 就是这个目录
        self.token_root: tuple[str, str] | None = None

    def GetToken(self, request: Any, context: Any) -> Any:
        self.calls.append(("GetToken", request.userName))
        if self.login_delay:
            time.sleep(self.login_delay)
        if not self.login_ok:
            return pb2.JWTToken(success=False, errorMessage="用户名或密码错误")
        return pb2.JWTToken(success=True, token=self.token)

    def FindFileByPath(self, request: Any, context: Any) -> Any:
        # 只答根目录自身，字段照 2026-11-10 对真实 CD2 的实测：真根目录 isRoot；令牌根目录回那个目录（名字、所在网盘）
        self.calls.append(("FindFileByPath", request.path))
        auth = dict(context.invocation_metadata()).get("authorization", "")
        if auth != f"Bearer {self.token}":
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "invalid token")
        if request.path != "/":
            context.abort(grpc.StatusCode.UNIMPLEMENTED, "fake only answers /")
        if self.token_root is None:
            return pb2.CloudDriveFile(name="/", fullPathName="/", isRoot=True, CloudAPI=pb2.CloudAPI(name="BaseFsApi"))
        name, drive = self.token_root
        return pb2.CloudDriveFile(name=name, fullPathName="/", isCloudRoot=name == drive, isCloudDirectory=True, CloudAPI=pb2.CloudAPI(name=drive))

    def GetSubFiles(self, request: Any, context: Any) -> Any:
        self.calls.append(("GetSubFiles", request.path))
        if self.list_delay:
            time.sleep(self.list_delay)
        auth = dict(context.invocation_metadata()).get("authorization", "")
        if auth != f"Bearer {self.token}":
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "invalid token")
        if request.path in self.fail_paths:
            context.abort(self.fail_paths[request.path], "forced failure")
        if self.existing_dirs is not None and request.path not in self.existing_dirs:
            context.abort(grpc.StatusCode.NOT_FOUND, f'find by path: "{request.path}" not found')
        if self.existing_dirs is not None:
            prefix = request.path.rstrip("/") + "/"
            children = sorted(d[len(prefix) :] for d in self.existing_dirs if d.startswith(prefix) and "/" not in d[len(prefix) :] and d != prefix)
            yield pb2.SubFilesReply(subFiles=[pb2.CloudDriveFile(name=name, fullPathName=prefix + name) for name in children])
            return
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


def _grpc_cfg(addr: str, *, token: str = "good-token", default_dir: str = "", auto_mkdir: bool = True) -> Cd2Config:
    return Cd2Config(mode="grpc", base_url="", grpc_addr=addr, token=token, default_dir=default_dir, auto_mkdir=auto_mkdir)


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


@pytest.mark.asyncio
async def test_verify_reads_nearest_existing_parent_when_save_dir_will_be_created(fake_cd2) -> None:
    # 真实 CD2 上实测：新的保存目录还没建、开着自动建目录时，「测试 CD2」以前直接报 NOT_FOUND，其实第一次投递会建好
    servicer, addr = fake_cd2
    servicer.existing_dirs = {"/", "/115open"}

    out = await _verify(_grpc_cfg(addr, default_dir="/115open/新目录/子目录"))

    assert out == {"ok": True, "path": "/115open", "missing_dir": "/115open/新目录/子目录"}
    assert servicer.calls == [("GetSubFiles", "/115open/新目录/子目录"), ("GetSubFiles", "/115open/新目录"), ("GetSubFiles", "/115open")]


@pytest.mark.asyncio
async def test_verify_says_save_dir_is_missing_when_auto_mkdir_is_off(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.existing_dirs = {"/", "/115open"}

    with pytest.raises(Cd2Error, match="保存目录 /115open/新目录 在 CD2 里不存在") as exc_info:
        await _verify(_grpc_cfg(addr, default_dir="/115open/新目录", auto_mkdir=False))

    assert "自动建目录" in str(exc_info.value)
    assert servicer.calls == [("GetSubFiles", "/115open/新目录")]


@pytest.mark.asyncio
async def test_verify_rejects_save_dir_outside_any_mounted_drive(fake_cd2) -> None:
    # 自动建目录建不了挂载点：/115 写错成不存在的网盘名时，投递一定失败，测试不能说可用
    servicer, addr = fake_cd2
    servicer.existing_dirs = {"/", "/115open"}

    with pytest.raises(Cd2Error, match="CD2 根目录下没有「115」") as exc_info:
        await _verify(_grpc_cfg(addr, default_dir="/115/电影"))

    assert "115open" in str(exc_info.value)


@pytest.mark.asyncio
async def test_verify_tells_rooted_token_users_to_drop_the_drive_name(fake_cd2) -> None:
    # 2026-11-10 真实 CD2：API Token 的根目录设在 /115open，保存目录照 CD2 网页写成 /115open/…，
    # 以前报「根目录下没有 115open（现在挂着：…）」，把 115open 里的文件夹说成挂载的网盘
    servicer, addr = fake_cd2
    servicer.token_root = ("115open", "115open")
    servicer.existing_dirs = {"/", "/SubNotifyHub-CD2测试", "/emby"}

    with pytest.raises(Cd2Error, match="这个 API Token 设了根目录「115open」") as exc_info:
        await _verify(_grpc_cfg(addr, default_dir="/115open/SubNotifyHub-CD2测试"))

    assert "改成 /SubNotifyHub-CD2测试" in str(exc_info.value)
    assert "现在挂着" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_verify_accepts_new_first_folder_under_a_rooted_token(fake_cd2) -> None:
    # 令牌根目录下的第一层是网盘里的普通文件夹，第一次投递时自动建
    servicer, addr = fake_cd2
    servicer.token_root = ("115open", "115open")
    servicer.existing_dirs = {"/", "/emby"}

    out = await _verify(_grpc_cfg(addr, default_dir="/SubNotifyHub/电影"))

    assert out == {"ok": True, "path": "/", "missing_dir": "/SubNotifyHub/电影"}


@pytest.mark.asyncio
async def test_verify_does_not_hide_auth_errors_behind_missing_dir(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.existing_dirs = {"/"}

    with pytest.raises(Cd2Error, match="Token"):
        await _verify(_grpc_cfg(addr, token="wrong-token", default_dir="/115open/新目录"))

    assert servicer.calls == [("GetSubFiles", "/115open/新目录")]


@pytest.mark.asyncio
async def test_verify_reports_other_errors_while_looking_for_a_parent(fake_cd2) -> None:
    # 找上级目录时遇到的不是「不存在」（权限、超时）：照实报，不能当成没有这一层继续往上找
    servicer, addr = fake_cd2
    servicer.existing_dirs = {"/", "/115open"}
    servicer.fail_paths = {"/115open": grpc.StatusCode.PERMISSION_DENIED}

    with pytest.raises(Cd2Error, match="Token"):
        await _verify(_grpc_cfg(addr, default_dir="/115open/新目录"))

    assert servicer.calls == [("GetSubFiles", "/115open/新目录"), ("GetSubFiles", "/115open")]
