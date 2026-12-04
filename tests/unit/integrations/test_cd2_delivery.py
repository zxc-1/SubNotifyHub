"""CD2 投递：提交、轮询、建目录，对着进程内的假 CD2 gRPC 服务端跑真实 proto 和 stub。

两种模式是同一个 gRPC 服务，只是鉴权不同（CloudAPI 账号密码换 JWT，gRPC 用 API Token），所以用例按模式参数化。
"""

from __future__ import annotations

import base64
import time
from concurrent import futures
from typing import Any

import grpc
import pytest
from clouddrive.proto import CloudDrive_pb2 as pb2
from clouddrive.proto import CloudDrive_pb2_grpc as pb2_grpc

from integrations import cd2_transport
from integrations.cd2_client import Cd2Client, Cd2Config, Cd2Error, Cd2RpcError

BTIH = "0123456789abcdef0123456789abcdef01234567"
MAGNET = f"magnet:?xt=urn:btih:{BTIH}&dn=demo"
OTHER_BTIH = "fedcba9876543210fedcba9876543210fedcba98"
MODES = ("cloudapi", "grpc")


class _FakeCd2(pb2_grpc.CloudDriveFileSrvServicer):
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.folders: set[str] = {"/", "/dl"}
        self.find_returns_empty = False
        self.find_error: grpc.StatusCode | None = None
        self.create_ok = True
        self.create_error: grpc.StatusCode | None = None
        self.add_ok = True
        self.add_error = ""
        # 真实 CD2 把 115 那边的拒绝当 gRPC 错误回来（比如「任务已存在」是 INTERNAL），不是 success=false
        self.add_status: grpc.StatusCode | None = None
        self.add_details = ""
        self.list_error: grpc.StatusCode | None = None
        # None：看到的是 CD2 真根目录；(目录名, 所在网盘)：API Token 设了根目录，"/" 就是这个目录
        self.token_root: tuple[str, str] | None = None
        # 不认识的 CD2 版本：真根目录只给名字「/」不带 isRoot（name_only），或只带 isRoot 换了名字（flag_only），都按真根目录处理
        self.root_variant = "real"
        self.delay = 0.0
        self.by_path: list[Any] = []
        self.all_pages: list[Any] = []
        self.page_size = 2
        self.page_base = 0

    def _auth(self, context: Any) -> None:
        auth = dict(context.invocation_metadata()).get("authorization", "")
        if auth not in ("Bearer api-token", "Bearer jwt-token"):
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "invalid token")

    def GetToken(self, request: Any, context: Any) -> Any:
        self.calls.append(("GetToken", request.userName))
        return pb2.JWTToken(success=True, token="jwt-token")

    def FindFileByPath(self, request: Any, context: Any) -> Any:
        # 和 python-clouddrive2 自己的用法一致：path 填完整路径，parentPath 留空。
        self._auth(context)
        self.calls.append(("FindFileByPath", (request.parentPath, request.path)))
        if self.find_error is not None:
            context.abort(self.find_error, "denied")
        full = request.path
        if full == "/":
            # 字段照 2026-11-10 对真实 CD2 的实测
            if self.root_variant == "name_only":
                return pb2.CloudDriveFile(name="/", fullPathName="/")
            if self.root_variant == "flag_only":
                return pb2.CloudDriveFile(name="CloudDrive", fullPathName="/", isRoot=True)
            if self.token_root is None:
                return pb2.CloudDriveFile(name="/", fullPathName="/", isRoot=True, isDirectory=True, CloudAPI=pb2.CloudAPI(name="BaseFsApi"))
            name, drive = self.token_root
            return pb2.CloudDriveFile(name=name, fullPathName="/", isDirectory=True, isCloudRoot=name == drive, CloudAPI=pb2.CloudAPI(name=drive))
        if full not in self.folders:
            if self.find_returns_empty:
                return pb2.CloudDriveFile()
            context.abort(grpc.StatusCode.NOT_FOUND, f"{full} not found")
        return pb2.CloudDriveFile(name=full.rsplit("/", 1)[-1], fullPathName=full, isDirectory=True)

    def CreateFolder(self, request: Any, context: Any) -> Any:
        self._auth(context)
        self.calls.append(("CreateFolder", (request.parentPath, request.folderName)))
        if self.create_error is not None:
            context.abort(self.create_error, "folder exists")
        if not self.create_ok:
            return pb2.CreateFolderResult(result=pb2.FileOperationResult(success=False, errorMessage="该目录不可写"))
        full = request.parentPath.rstrip("/") + "/" + request.folderName
        self.folders.add(full)
        return pb2.CreateFolderResult(
            folderCreated=pb2.CloudDriveFile(name=request.folderName, fullPathName=full, isDirectory=True),
            result=pb2.FileOperationResult(success=True),
        )

    def GetSubFiles(self, request: Any, context: Any) -> Any:
        self._auth(context)
        self.calls.append(("GetSubFiles", request.path))
        prefix = request.path.rstrip("/") + "/"
        names = sorted(f[len(prefix) :] for f in self.folders if f.startswith(prefix) and f != prefix and "/" not in f[len(prefix) :])
        yield pb2.SubFilesReply(subFiles=[pb2.CloudDriveFile(name=name, fullPathName=prefix + name, isDirectory=True) for name in names])

    def AddOfflineFiles(self, request: Any, context: Any) -> Any:
        self._auth(context)
        if self.delay:
            time.sleep(self.delay)
        self.calls.append(("AddOfflineFiles", (request.urls, request.toFolder)))
        if self.add_status is not None:
            context.abort(self.add_status, self.add_details)
        if not self.add_ok:
            return pb2.FileOperationResult(success=False, errorMessage=self.add_error)
        return pb2.FileOperationResult(success=True)

    def ListOfflineFilesByPath(self, request: Any, context: Any) -> Any:
        self._auth(context)
        self.calls.append(("ListOfflineFilesByPath", (request.path, request.forceRefresh)))
        if self.list_error is not None:
            context.abort(self.list_error, "list exploded")
        return pb2.OfflineFileListResult(offlineFiles=self.by_path)

    def ListAllOfflineFiles(self, request: Any, context: Any) -> Any:
        self._auth(context)
        self.calls.append(("ListAllOfflineFiles", (request.cloudName, request.cloudAccountId, request.page)))
        page_count = (len(self.all_pages) + self.page_size - 1) // self.page_size
        index = request.page - self.page_base
        if index < 0:
            # 页码从 1 开始的服务端把 0 当成第 1 页
            index = 0
        chunk = self.all_pages[index * self.page_size : (index + 1) * self.page_size]
        return pb2.OfflineFileListAllResult(
            pageNo=index + self.page_base,
            pageCount=page_count,
            totalCount=len(self.all_pages),
            offlineFiles=chunk,
        )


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


def _cfg(mode: str, addr: str, **overrides: Any) -> Cd2Config:
    common: dict[str, Any] = {"default_dir": "", "auto_mkdir": False}
    common.update(overrides)
    if mode == "cloudapi":
        return Cd2Config(mode="cloudapi", base_url=f"http://{addr}", username="admin", password="pw", **common)
    return Cd2Config(mode="grpc", base_url="", grpc_addr=addr, token="api-token", **common)


def _offline(info_hash: str, status: int, *, done: float = 0.0, url: str = "") -> Any:
    return pb2.OfflineFile(name="demo", infoHash=info_hash, status=status, percendDone=done, url=url)


def _calls(servicer: _FakeCd2, rpc: str) -> list[Any]:
    return [args for name, args in servicer.calls if name == rpc]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_submit_sends_magnet_to_folder_and_uses_btih_as_task_id(fake_cd2, mode: str) -> None:
    servicer, addr = fake_cd2
    cli = Cd2Client(_cfg(mode, addr))
    try:
        out = await cli.add_offline(MAGNET, "/dl")
    finally:
        await cli.aclose()

    assert out["ok"] is True
    assert out["task_id"] == BTIH
    assert _calls(servicer, "AddOfflineFiles") == [(MAGNET, "/dl")]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_submit_reports_cd2_error_message(fake_cd2, mode: str) -> None:
    servicer, addr = fake_cd2
    servicer.add_ok = False
    servicer.add_error = "该目录不支持离线下载"
    cli = Cd2Client(_cfg(mode, addr))
    try:
        with pytest.raises(Cd2Error, match="该目录不支持离线下载"):
            await cli.add_offline(MAGNET, "/dl")
    finally:
        await cli.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_submit_treats_task_already_in_offline_list_as_submitted(fake_cd2, mode: str) -> None:
    # 上次提交其实已受理（响应超时）或重复提交：CD2 报错，但任务已经在离线列表里。
    servicer, addr = fake_cd2
    servicer.add_ok = False
    servicer.add_error = "任务已存在"
    servicer.by_path = [_offline(BTIH.upper(), pb2.OfflineFileStatus_OFFLINE_DOWNLOADING)]
    cli = Cd2Client(_cfg(mode, addr))
    try:
        out = await cli.add_offline(MAGNET, "/dl")
    finally:
        await cli.aclose()

    assert out["ok"] is True
    assert out["task_id"] == BTIH


# 2026-11-09 对真实 CD2（115open）重复投递同一个磁力时 gRPC 回的原文，账号号换成了假的
DUPLICATE_DETAILS = "api error Cloud 115open(1001) api error: code: 10008, message: 任务已存在，请勿输入重复的链接地址"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_submit_treats_duplicate_reported_as_grpc_error_as_submitted(fake_cd2, mode: str) -> None:
    # 上次提交其实已受理、这次是重试：CD2 回 INTERNAL「任务已存在」，任务就在保存目录的离线列表里
    servicer, addr = fake_cd2
    servicer.add_status = grpc.StatusCode.INTERNAL
    servicer.add_details = DUPLICATE_DETAILS
    servicer.by_path = [_offline(BTIH.upper(), pb2.OfflineFileStatus_OFFLINE_DOWNLOADING)]
    cli = Cd2Client(_cfg(mode, addr))
    try:
        out = await cli.add_offline(MAGNET, "/dl")
    finally:
        await cli.aclose()

    assert out == {"ok": True, "task_id": BTIH}
    assert [path for path, _force in _calls(servicer, "ListOfflineFilesByPath")] == ["/dl"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_submit_reports_grpc_error_when_task_is_not_in_offline_list(fake_cd2, mode: str) -> None:
    # 同一个磁力的任务在 115 别的目录里：保存目录的离线列表里没有它，照实报 CD2 的原话
    servicer, addr = fake_cd2
    servicer.add_status = grpc.StatusCode.INTERNAL
    servicer.add_details = DUPLICATE_DETAILS
    servicer.by_path = [_offline(OTHER_BTIH, pb2.OfflineFileStatus_OFFLINE_DOWNLOADING)]
    cli = Cd2Client(_cfg(mode, addr))
    try:
        with pytest.raises(Cd2RpcError, match="任务已存在，请勿输入重复的链接地址") as caught:
            await cli.add_offline(MAGNET, "/dl")
    finally:
        await cli.aclose()

    assert caught.value.code == "INTERNAL"
    assert "核对离线列表也失败了" not in str(caught.value)


@pytest.mark.asyncio
async def test_submit_names_both_failures_when_offline_list_check_also_fails(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.add_status = grpc.StatusCode.INTERNAL
    servicer.add_details = DUPLICATE_DETAILS
    servicer.list_error = grpc.StatusCode.INTERNAL
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        with pytest.raises(Cd2RpcError, match="任务已存在.*核对离线列表也失败了.*list exploded") as caught:
            await cli.add_offline(MAGNET, "/dl")
    finally:
        await cli.aclose()

    assert caught.value.code == "INTERNAL"


@pytest.mark.asyncio
async def test_submit_rereads_offline_list_after_grpc_error(fake_cd2) -> None:
    # 同一个客户端先查过保存目录（当时还没有这个任务），提交报错后核对要重新读列表，不能用旧的
    servicer, addr = fake_cd2
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        assert (await cli.get_download_task(BTIH, save_path="/dl"))["status"] == "not_found"
        servicer.add_status = grpc.StatusCode.INTERNAL
        servicer.add_details = DUPLICATE_DETAILS
        servicer.by_path = [_offline(BTIH.upper(), pb2.OfflineFileStatus_OFFLINE_DOWNLOADING)]
        out = await cli.add_offline(MAGNET, "/dl")
    finally:
        await cli.aclose()

    assert out == {"ok": True, "task_id": BTIH}


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.PERMISSION_DENIED, grpc.StatusCode.UNAVAILABLE])
async def test_submit_skips_offline_list_check_when_request_never_got_through(fake_cd2, status: grpc.StatusCode) -> None:
    # Token 被拒、连不上：离线列表一样查不了，再查一次只会多等一轮、多报一句「核对也失败了」
    servicer, addr = fake_cd2
    servicer.add_status = status
    servicer.add_details = "rejected"
    servicer.by_path = [_offline(BTIH.upper(), pb2.OfflineFileStatus_OFFLINE_DOWNLOADING)]
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        with pytest.raises(Cd2RpcError) as caught:
            await cli.add_offline(MAGNET, "/dl")
    finally:
        await cli.aclose()

    assert caught.value.code == status.name
    assert _calls(servicer, "ListOfflineFilesByPath") == []


@pytest.mark.asyncio
async def test_submit_treats_timed_out_request_as_submitted_when_task_is_listed(fake_cd2, monkeypatch: pytest.MonkeyPatch) -> None:
    # 提交超时但 CD2 其实已经受理：离线列表里有这个任务就算已提交，不报失败让人重发
    servicer, addr = fake_cd2
    servicer.delay = 1.0
    servicer.by_path = [_offline(BTIH.upper(), pb2.OfflineFileStatus_OFFLINE_DOWNLOADING)]
    monkeypatch.setattr(cd2_transport, "RPC_TIMEOUT_SEC", 0.2, raising=False)
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        out = await cli.add_offline(MAGNET, "/dl")
    finally:
        await cli.aclose()

    assert out == {"ok": True, "task_id": BTIH}


@pytest.mark.asyncio
async def test_submit_rejects_magnet_without_btih(fake_cd2) -> None:
    servicer, addr = fake_cd2
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        with pytest.raises(Cd2Error, match="cd2_missing_task_id"):
            await cli.add_offline("magnet:?dn=no-hash", "/dl")
    finally:
        await cli.aclose()

    # 没有 btih 就没法在离线列表里找到它，提交了也查不到结果，所以不提交。
    assert _calls(servicer, "AddOfflineFiles") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_poll_finds_task_by_btih_in_save_dir(fake_cd2, mode: str) -> None:
    servicer, addr = fake_cd2
    servicer.by_path = [
        _offline(OTHER_BTIH, pb2.OfflineFileStatus_OFFLINE_DOWNLOADING),
        _offline(BTIH.upper(), pb2.OfflineFileStatus_OFFLINE_FINISHED, done=100.0),
    ]
    cli = Cd2Client(_cfg(mode, addr))
    try:
        out = await cli.get_download_task(BTIH, save_path="/dl/")
    finally:
        await cli.aclose()

    assert out["status"] == "success"
    assert out["progress"] == 100
    assert _calls(servicer, "ListOfflineFilesByPath") == [("/dl", True)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (pb2.OfflineFileStatus_OFFLINE_INIT, "pending"),
        (pb2.OfflineFileStatus_OFFLINE_DOWNLOADING, "running"),
        (pb2.OfflineFileStatus_OFFLINE_ERROR, "failed"),
        (pb2.OfflineFileStatus_OFFLINE_UNKNOWN, "pending"),
    ],
)
async def test_poll_maps_offline_status(fake_cd2, status: int, expected: str) -> None:
    servicer, addr = fake_cd2
    servicer.by_path = [_offline(BTIH, status, done=40.0)]
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        out = await cli.get_download_task(BTIH, save_path="/dl")
    finally:
        await cli.aclose()

    assert out["status"] == expected
    if expected == "failed":
        assert "OFFLINE_ERROR" in out["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "done", "expected"),
    [
        (pb2.OfflineFileStatus_OFFLINE_DOWNLOADING, 55.0, 55),
        # 没下完不显示 100
        (pb2.OfflineFileStatus_OFFLINE_DOWNLOADING, 99.6, 99),
        (pb2.OfflineFileStatus_OFFLINE_DOWNLOADING, 250.0, 100),
        (pb2.OfflineFileStatus_OFFLINE_DOWNLOADING, float("nan"), None),
        (pb2.OfflineFileStatus_OFFLINE_FINISHED, 0.0, 100),
    ],
)
async def test_poll_reports_progress_as_whole_percent(fake_cd2, status: int, done: float, expected: int | None) -> None:
    servicer, addr = fake_cd2
    servicer.by_path = [_offline(BTIH, status, done=done)]
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        out = await cli.get_download_task(BTIH, save_path="/dl")
    finally:
        await cli.aclose()

    assert out.get("progress") == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_poll_reports_not_found_when_task_missing(fake_cd2, mode: str) -> None:
    servicer, addr = fake_cd2
    servicer.by_path = [_offline(OTHER_BTIH, pb2.OfflineFileStatus_OFFLINE_FINISHED)]
    cli = Cd2Client(_cfg(mode, addr))
    try:
        out = await cli.get_download_task(BTIH, save_path="/dl")
    finally:
        await cli.aclose()

    assert out["status"] == "not_found"


@pytest.mark.asyncio
async def test_poll_reports_the_task_name_cd2_shows(fake_cd2) -> None:
    # 任务从离线列表里消失后，靠这个名字去保存目录里找下好的文件
    servicer, addr = fake_cd2
    servicer.by_path = [_offline(BTIH, pb2.OfflineFileStatus_OFFLINE_DOWNLOADING, done=10.0)]
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        out = await cli.get_download_task(BTIH, save_path="/dl")
    finally:
        await cli.aclose()

    assert out["name"] == "demo"


@pytest.mark.asyncio
async def test_path_exists_only_treats_not_found_as_missing(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.folders.add("/dl/demo")
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        assert await cli.path_exists("/dl/demo") is True
        assert await cli.path_exists("/dl/other") is False
        # 权限、网络错误不能当成「没有」：否则下好的任务会被判失败
        servicer.find_error = grpc.StatusCode.PERMISSION_DENIED
        with pytest.raises(Cd2RpcError):
            await cli.path_exists("/dl/demo")
    finally:
        await cli.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("page_base", [0, 1])
async def test_poll_pages_all_offline_files_when_not_in_save_dir(fake_cd2, page_base: int) -> None:
    # 页码从 0 还是 1 开始文档没写：两种服务端都要能翻到最后一页。
    servicer, addr = fake_cd2
    servicer.page_base = page_base
    servicer.all_pages = [_offline(f"{i:040x}", pb2.OfflineFileStatus_OFFLINE_FINISHED) for i in range(5)]
    servicer.all_pages.append(_offline(BTIH, pb2.OfflineFileStatus_OFFLINE_DOWNLOADING, done=55.0))
    cli = Cd2Client(_cfg("grpc", addr, cloud_name="115", cloud_account_id="acct-1"))
    try:
        out = await cli.get_download_task(BTIH, save_path="/dl")
    finally:
        await cli.aclose()

    assert out["status"] == "running"
    pages = _calls(servicer, "ListAllOfflineFiles")
    assert {(name, account) for name, account, _page in pages} == {("115", "acct-1")}
    # 3 页数据，最多多试一次越界页
    assert len(pages) <= 4


@pytest.mark.asyncio
async def test_poll_lists_each_dir_once_per_client(fake_cd2) -> None:
    # 轮询每轮新建一个客户端；同一轮里同一个目录下的多个任务只查一次离线列表。
    servicer, addr = fake_cd2
    servicer.by_path = [
        _offline(BTIH, pb2.OfflineFileStatus_OFFLINE_FINISHED),
        _offline(OTHER_BTIH, pb2.OfflineFileStatus_OFFLINE_DOWNLOADING),
    ]
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        first = await cli.get_download_task(BTIH, save_path="/dl")
        second = await cli.get_download_task(OTHER_BTIH, save_path="/dl")
    finally:
        await cli.aclose()

    assert (first["status"], second["status"]) == ("success", "running")
    assert len(_calls(servicer, "ListOfflineFilesByPath")) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_base32_magnet_round_trips_to_hex_info_hash(fake_cd2, mode: str) -> None:
    servicer, addr = fake_cd2
    b32 = base64.b32encode(bytes.fromhex(BTIH)).decode()
    servicer.by_path = [_offline(BTIH, pb2.OfflineFileStatus_OFFLINE_FINISHED)]
    cli = Cd2Client(_cfg(mode, addr))
    try:
        submitted = await cli.add_offline(f"magnet:?xt=urn:btih:{b32}", "/dl")
        polled = await cli.get_download_task(submitted["task_id"], save_path="/dl")
    finally:
        await cli.aclose()

    assert submitted["task_id"] == BTIH
    assert polled["status"] == "success"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_mkdirp_creates_missing_folder_without_double_slashes(fake_cd2, mode: str) -> None:
    servicer, addr = fake_cd2
    cli = Cd2Client(_cfg(mode, addr))
    try:
        await cli.mkdirp("/dl/new")
    finally:
        await cli.aclose()

    assert _calls(servicer, "FindFileByPath") == [("", "/dl"), ("", "/dl/new")]
    assert _calls(servicer, "CreateFolder") == [("/dl", "new")]
    sent = [args for name, args in servicer.calls if name in ("FindFileByPath", "CreateFolder")]
    assert not any("//" in part for args in sent for part in args)


@pytest.mark.asyncio
async def test_mkdirp_collapses_repeated_slashes_in_configured_path(fake_cd2) -> None:
    servicer, addr = fake_cd2
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        await cli.mkdirp("dl//new/")
    finally:
        await cli.aclose()

    assert _calls(servicer, "CreateFolder") == [("/dl", "new")]


@pytest.mark.asyncio
async def test_mkdirp_accepts_folder_created_concurrently(fake_cd2) -> None:
    # 同一轮里另一个任务刚好先建了同一个目录：CD2 回 ALREADY_EXISTS，当作已存在。
    servicer, addr = fake_cd2
    servicer.create_error = grpc.StatusCode.ALREADY_EXISTS
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        await cli.mkdirp("/dl/new")
    finally:
        await cli.aclose()

    assert _calls(servicer, "CreateFolder") == [("/dl", "new")]


@pytest.mark.asyncio
async def test_mkdirp_raises_when_create_folder_fails(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.create_ok = False
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        with pytest.raises(Cd2Error, match="该目录不可写"):
            await cli.mkdirp("/dl/new")
    finally:
        await cli.aclose()


@pytest.mark.asyncio
async def test_mkdirp_treats_empty_find_result_as_missing(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.find_returns_empty = True
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        await cli.mkdirp("/dl/new")
    finally:
        await cli.aclose()

    assert _calls(servicer, "CreateFolder") == [("/dl", "new")]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_mkdirp_does_not_create_a_drive_at_cd2_root(fake_cd2, mode: str) -> None:
    # CD2 真根目录下只有挂载的网盘：第一层不存在就是网盘名写错了，自动建目录建不出网盘，和「测试 CD2」一样照实报
    servicer, addr = fake_cd2
    servicer.folders = {"/", "/115open"}
    cli = Cd2Client(_cfg(mode, addr))
    try:
        with pytest.raises(Cd2Error, match="CD2 根目录下没有「115opne」") as caught:
            await cli.mkdirp("/115opne/电影")
    finally:
        await cli.aclose()

    assert "现在挂着：115open" in str(caught.value)
    assert _calls(servicer, "CreateFolder") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["name_only", "flag_only"])
async def test_mkdirp_treats_either_root_signal_as_cd2_root(fake_cd2, variant: str) -> None:
    servicer, addr = fake_cd2
    servicer.root_variant = variant
    servicer.folders = {"/", "/115open"}
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        with pytest.raises(Cd2Error, match="CD2 根目录下没有「115opne」"):
            await cli.mkdirp("/115opne/电影")
    finally:
        await cli.aclose()

    assert _calls(servicer, "CreateFolder") == []


@pytest.mark.asyncio
async def test_mkdirp_does_not_nest_the_token_root_name_inside_itself(fake_cd2) -> None:
    # 令牌根目录是 /115open/emby，保存目录写成 /emby/电影：多写了根目录自己这一层
    servicer, addr = fake_cd2
    servicer.token_root = ("emby", "115open")
    servicer.folders = {"/"}
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        with pytest.raises(Cd2Error, match="不要从「emby」写起：改成 /电影"):
            await cli.mkdirp("/emby/电影")
    finally:
        await cli.aclose()

    assert _calls(servicer, "CreateFolder") == []


@pytest.mark.asyncio
async def test_submit_does_not_nest_the_drive_name_under_a_rooted_token(fake_cd2) -> None:
    # 2026-11-10 真实 CD2：API Token 的根目录设在 /115open 时路径都相对它。照 CD2 网页抄成 /115open/xxx，
    # 以前开着自动建目录会在令牌根目录下再建一个「115open」，文件投到 /115open/115open/xxx
    servicer, addr = fake_cd2
    servicer.token_root = ("115open", "115open")
    servicer.folders = {"/", "/SubNotifyHub-CD2测试"}
    cli = Cd2Client(_cfg("grpc", addr, auto_mkdir=True))
    try:
        with pytest.raises(Cd2Error, match="这个 API Token 设了根目录「115open」") as caught:
            await cli.add_offline(MAGNET, "/115open/SubNotifyHub-CD2测试")
    finally:
        await cli.aclose()

    assert "改成 /SubNotifyHub-CD2测试" in str(caught.value)
    assert _calls(servicer, "CreateFolder") == []
    assert _calls(servicer, "AddOfflineFiles") == []


@pytest.mark.asyncio
async def test_mkdirp_suggests_path_relative_to_a_deeper_token_root(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.token_root = ("emby", "115open")
    servicer.folders = {"/"}
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        with pytest.raises(Cd2Error, match="这个 API Token 设了根目录「emby」（在网盘「115open」里）") as caught:
            await cli.mkdirp("/115open/emby/电影/新片")
    finally:
        await cli.aclose()

    assert "改成 /电影/新片" in str(caught.value)
    assert _calls(servicer, "CreateFolder") == []


@pytest.mark.asyncio
async def test_mkdirp_names_the_only_reachable_folder_when_path_is_outside_token_root(fake_cd2) -> None:
    servicer, addr = fake_cd2
    servicer.token_root = ("emby", "115open")
    servicer.folders = {"/"}
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        with pytest.raises(Cd2Error, match="只能访问「emby」里面的目录") as caught:
            await cli.mkdirp("/115open/电影")
    finally:
        await cli.aclose()

    assert "改成" not in str(caught.value)
    assert _calls(servicer, "CreateFolder") == []


@pytest.mark.asyncio
async def test_mkdirp_creates_new_first_folder_under_a_rooted_token(fake_cd2) -> None:
    # 令牌根目录下的第一层是网盘里的普通文件夹，照常建
    servicer, addr = fake_cd2
    servicer.token_root = ("115open", "115open")
    servicer.folders = {"/", "/emby"}
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        await cli.mkdirp("/SubNotifyHub/电影")
    finally:
        await cli.aclose()

    assert _calls(servicer, "CreateFolder") == [("/", "SubNotifyHub"), ("/SubNotifyHub", "电影")]


@pytest.mark.asyncio
async def test_mkdirp_does_not_create_folder_when_lookup_is_denied(fake_cd2) -> None:
    # 权限、连接、超时错误不是「目录不存在」，不能接着去建目录。
    servicer, addr = fake_cd2
    servicer.find_error = grpc.StatusCode.PERMISSION_DENIED
    cli = Cd2Client(_cfg("grpc", addr))
    try:
        with pytest.raises(Cd2Error):
            await cli.mkdirp("/dl/new")
    finally:
        await cli.aclose()

    assert _calls(servicer, "CreateFolder") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_rpc_times_out(fake_cd2, mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    servicer, addr = fake_cd2
    servicer.delay = 1.0
    monkeypatch.setattr(cd2_transport, "RPC_TIMEOUT_SEC", 0.2, raising=False)
    cli = Cd2Client(_cfg(mode, addr))
    try:
        with pytest.raises(Cd2Error, match="超时"):
            await cli.add_offline(MAGNET, "/dl")
    finally:
        await cli.aclose()
