"""CloudDrive2 (CD2) integration.

两种连接方式是同一个 gRPC 服务 CloudDriveFileSrv，区别只在鉴权：cloudapi 用账号密码调 GetToken 换 JWT，
grpc 用 CloudDrive2 里签发的 API Token。请求和应答用 python-clouddrive2（import 名 `clouddrive`）自带的
proto；接口与字段以官方 https://www.clouddrive2.com/api/clouddrive.proto 为准。

- 传输、登录、超时：integrations/cd2_transport.py
- 提交离线下载：integrations/cd2_offline_flow.py
- 查询离线任务：integrations/cd2_task_flow.py
"""

from __future__ import annotations

import asyncio
import base64
import inspect
import re
from dataclasses import dataclass
from typing import Any

from core.logging import get_biz_logger_adapter

log = get_biz_logger_adapter(__name__)

_BTih_RE = re.compile(r"btih:([0-9a-fA-F]{40}|[A-Z2-7]{32})")


def _extract_btih(magnet: str) -> str:
    """Extract BTIH infohash from a magnet link.

    Returns lowercase hex when possible (base32 will be decoded to hex).
    """

    m = (magnet or "").strip()
    if not m:
        return ""

    mo = _BTih_RE.search(m)
    if not mo:
        return ""

    v = (mo.group(1) or "").strip()
    if not v:
        return ""

    # base32 -> hex
    if len(v) == 32 and re.fullmatch(r"[A-Z2-7]+", v, flags=re.I):
        try:
            return base64.b32decode(v.upper()).hex()
        except Exception:
            return v

    # hex
    if len(v) == 40 and re.fullmatch(r"[0-9a-fA-F]+", v):
        return v.lower()

    return v


class Cd2Error(RuntimeError):
    """CD2 integration error (human-meaningful message in .args[0])."""


class Cd2RpcError(Cd2Error):
    """A gRPC call failed; `.code` is the status name (NOT_FOUND, UNAUTHENTICATED, ...) for callers that branch on it."""

    def __init__(self, message: str, *, code: str = "UNKNOWN"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Cd2Config:
    mode: str  # cloudapi | grpc
    base_url: str  # http(s)://host:19798 (UI + CloudAPI)
    username: str = ""
    password: str = ""
    grpc_addr: str = ""  # host:port (optional)
    token: str = ""  # bearer token (grpc metadata); REQUIRED when mode=grpc
    default_dir: str = ""
    auto_mkdir: bool = True

    # Optional: 保存目录的离线列表里找不到任务时，用这两项翻整个网盘账号的离线列表（ListAllOfflineFiles）。
    cloud_name: str = ""
    cloud_account_id: str = ""


def _norm_path(p: str) -> str:
    """Absolute CD2 path: leading "/", repeated "/" collapsed, no trailing "/" (except root)."""

    p = re.sub(r"/+", "/", (p or "").strip())
    if not p.startswith("/"):
        p = "/" + p
    if len(p) > 1 and p.endswith("/"):
        p = p[:-1]
    return p


def _split_parts(path: str) -> list[str]:
    path = _norm_path(path)
    if path == "/":
        return []
    return [x for x in path.split("/") if x]


def _token_root_hint(parts: list[str], root_name: str, drive: str) -> str:
    where = f"「{root_name}」" if root_name == drive else f"「{root_name}」（在网盘「{drive}」里）"
    text = f"这个 API Token 设了根目录{where}，保存目录要写成相对这个根目录的路径，不要从「{parts[0]}」写起"
    if root_name not in parts:
        return f"{text}；这个令牌只能访问「{root_name}」里面的目录"
    rest = parts[parts.index(root_name) + 1 :]
    return f"{text}：改成 /{'/'.join(rest)}"


def _ensure_dep():
    try:
        import clouddrive  # type: ignore

        return clouddrive
    except Exception as e:
        raise Cd2Error("缺少依赖 python-clouddrive2：请在 requirements/requirements.txt 中安装 python-clouddrive2") from e


def _get_pb2():
    """Import CloudDrive2 generated protos from python-clouddrive2."""

    try:
        from clouddrive.proto import (
            CloudDrive_pb2,  # type: ignore
            CloudDrive_pb2_grpc,  # type: ignore
        )

        return CloudDrive_pb2, CloudDrive_pb2_grpc
    except Exception as e:
        raise Cd2Error("无法导入 CloudDrive2 gRPC proto（clouddrive.proto.CloudDrive_pb2*）") from e


def _grpc_metadata(cfg: Cd2Config) -> list[tuple[str, str]]:
    token = (cfg.token or "").strip()
    if not token:
        return []

    # grpc metadata keys must be lowercase
    return [("authorization", f"Bearer {token}")]


def extract_btih(magnet: str) -> str:
    return _extract_btih(magnet)


def normalize_path(path: str) -> str:
    return _norm_path(path)


def get_pb2() -> tuple[Any, Any]:
    return _get_pb2()


class Cd2Client:
    def __init__(self, cfg: Cd2Config):
        self.cfg = cfg
        self._client: Any = None
        self._grpc_channel: Any = None
        # 离线列表按目录（或 ":all"）缓存在客户端上：轮询每轮新建客户端，同一轮里同一目录只查一次。
        self._offline_lists: dict[str, list[Any]] = {}

    def _connect(self) -> None:
        from integrations import cd2_transport

        cd2_transport.connect_client(self)

    async def aclose(self) -> None:
        channel = getattr(self, "_grpc_channel", None)
        client = getattr(self, "_client", None)
        self._grpc_channel = None
        self._client = None

        await self._close_resource_best_effort(channel)
        if client is not channel:
            await self._close_resource_best_effort(client)

    async def _close_resource_best_effort(self, resource: Any) -> None:
        if resource is None:
            return
        for name in ("aclose", "close"):
            close = getattr(resource, name, None)
            if not callable(close):
                continue
            try:
                result = close()
                if inspect.isawaitable(result):
                    await result
            except Exception:
                return
            return

    async def aconnect(self) -> None:
        """Connect (and log in for CloudAPI) once; the blocking gRPC work runs in a worker thread."""

        if self._client is None:
            await asyncio.to_thread(self._connect)

    async def _call_rpc(self, rpc_name: str, req: Any | None) -> Any:
        from integrations import cd2_transport

        return await cd2_transport.call_rpc(self, rpc_name, req)

    async def verify(self) -> dict[str, Any]:
        """Really list the default dir (or "/") once; raises Cd2Error with a human-readable reason.

        保存目录还没建、开着自动建目录时第一次投递会建好：改读最近一层已有的上级目录，结果里带 missing_dir。
        自动建目录建不了挂载点，缺的是根目录下那一层（网盘名写错）时照样报错。
        """

        from integrations import cd2_transport

        target = _norm_path(self.cfg.default_dir or "/")
        try:
            return await cd2_transport.probe_root(self, target)
        except Cd2RpcError as exc:
            if exc.code != "NOT_FOUND" or target == "/":
                raise
            missing = exc
        if not self.cfg.auto_mkdir:
            raise Cd2Error(f"保存目录 {target} 在 CD2 里不存在：先在 CloudDrive2 里建好，或打开「自动建目录」") from missing
        return await self._verify_nearest_parent(target)

    async def _verify_nearest_parent(self, target: str) -> dict[str, Any]:
        from integrations import cd2_transport

        parts = _split_parts(target)
        for depth in range(len(parts) - 1, 0, -1):
            parent = _norm_path("/" + "/".join(parts[:depth]))
            try:
                found = await cd2_transport.probe_root(self, parent)
            except Cd2RpcError as exc:
                if exc.code == "NOT_FOUND":
                    continue
                raise
            return {**found, "missing_dir": target}
        refusal = await self._top_level_refusal(parts)
        if refusal:
            raise Cd2Error(refusal)
        return {"ok": True, "path": "/", "missing_dir": target}

    async def _top_level_refusal(self, parts: list[str]) -> str | None:
        """保存路径的第一层不存在时能不能自动建：能建返回 None，不能建返回给人看的原因。

        2026-11-10 对真实 CD2 实测：账号密码登录、没设根目录的 API Token 查 "/" 得到 CD2 真根目录（isRoot），
        下面只有挂载的网盘，建不了，第一层不存在就是网盘名写错了。API Token 设了根目录时，"/" 就是那个目录本身
        （名字是目录名，CloudAPI 是所在网盘），下面是网盘里的普通文件夹，可以建；但第一层写成网盘名或这个目录名，
        是照 CD2 网页抄了完整路径，建出来会多套一层。
        """

        from integrations import cd2_transport

        pb2, _ = _get_pb2()
        root = await self._call_rpc("FindFileByPath", pb2.FindFileByPathRequest(path="/"))
        if root.isRoot or root.name in ("", "/"):
            mounts = await cd2_transport.first_page_names(self, "/")
            return f"CD2 根目录下没有「{parts[0]}」：保存目录要放在已挂载的网盘下面（现在挂着：{'、'.join(mounts) or '没有网盘'}）"
        drive = root.CloudAPI.name or root.name
        if parts[0] not in (drive, root.name):
            return None
        return _token_root_hint(parts, root.name, drive)

    async def path_exists(self, path: str) -> bool:
        """A file or folder exists at this full path (same rule as _folder_exists: only NOT_FOUND / empty mean missing)."""

        return await self._folder_exists(path)

    async def _folder_exists(self, path: str) -> bool:
        """FindFileByPath takes the full path. Only NOT_FOUND or an empty reply mean "missing"; auth, network and timeout errors raise."""

        pb2, _ = _get_pb2()
        full = _norm_path(path)
        try:
            found = await self._call_rpc("FindFileByPath", pb2.FindFileByPathRequest(path=full))
        except Cd2RpcError as exc:
            if exc.code == "NOT_FOUND":
                return False
            raise
        return bool(found.name or found.fullPathName or found.id)

    async def _mkdir_one(self, full_path: str) -> None:
        """Create one directory (its parent must already exist)."""

        pb2, _ = _get_pb2()
        full_path = _norm_path(full_path)
        parent, name = full_path.rsplit("/", 1)
        if not name:
            return
        req = pb2.CreateFolderRequest(parentPath=parent or "/", folderName=name)
        try:
            resp = await self._call_rpc("CreateFolder", req)
        except Cd2RpcError as exc:
            # 另一个任务刚好先建好了同一个目录
            if exc.code == "ALREADY_EXISTS":
                return
            raise
        # 不带 result 的老版本应答当作成功；带了就以 result.success 为准。
        if resp.HasField("result") and not resp.result.success:
            reason = resp.result.errorMessage.strip() or "CD2 没有说明原因"
            raise Cd2Error(f"CD2 建目录失败：{full_path}：{reason}")

    async def mkdirp(self, path: str) -> None:
        """Ensure directory exists (mkdir -p). 第一层不存在时先确认能建（见 _top_level_refusal），建不了就报原因。"""

        parts = _split_parts(path)
        cur = "/"
        for depth, seg in enumerate(parts):
            cur = _norm_path(cur + "/" + seg)
            if await self._folder_exists(cur):
                continue
            if depth == 0:
                refusal = await self._top_level_refusal(parts)
                if refusal:
                    raise Cd2Error(refusal)
            await self._mkdir_one(cur)

    async def ensure_dir(self, path: str) -> None:
        if not self.cfg.auto_mkdir:
            return
        await self.mkdirp(path)

    async def add_offline(self, magnet: str, save_path: str, title: str = "") -> dict[str, Any]:
        """Submit a magnet; the returned task_id is its btih (CD2 does not return a task id)."""

        from integrations import cd2_offline_flow

        return await cd2_offline_flow.add_offline(self, magnet, save_path, title)

    async def get_download_task(self, task_id: str, *, save_path: str = "") -> dict[str, Any]:
        """Look up a submitted task by btih in CD2's offline lists; status "not_found" when CD2 does not list it."""

        from integrations import cd2_task_flow

        return await cd2_task_flow.get_download_task(self, task_id, save_path=save_path)
