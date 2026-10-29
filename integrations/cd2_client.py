"""CloudDrive2 (CD2) integration.

This repo integrates with CloudDrive2 via python-clouddrive2 (import name:
`clouddrive`). Different deployments may expose slightly different proto / RPC
surfaces, so this client is written to be tolerant to:

- field name differences (savePath vs save_path, taskId vs id, ...)
- RPC name differences (AddOfflineFiles vs AddOfflineFile vs AddOffline)

⚠️ Important: In the user's runtime environment, CreateFolderRequest fields are
['parentPath', 'folderName'] (NOT parentId). This client therefore never sends
parentId.
"""

from __future__ import annotations

import asyncio
import base64
import inspect
import re
from dataclasses import dataclass
from typing import Any, Optional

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


def _resp_is_success(resp: Any) -> bool:
    """Best-effort success detector for different proto response types."""

    if resp is None:
        return False

    succ = _extract_attr(resp, ("success", "ok", "succeed", "succeeded", "result"))
    if isinstance(succ, bool):
        return succ
    if isinstance(succ, (int, float)):
        return int(succ) == 1
    if isinstance(succ, str):
        normalized = succ.strip().lower()
        if normalized in {"1", "true", "yes", "y", "on", "ok", "success", "succeeded"}:
            return True
        if normalized in {"0", "false", "no", "n", "off", "fail", "failed", "error"}:
            return False

    code = _extract_attr(resp, ("code", "status", "statusCode", "status_code"))
    if isinstance(code, (int, float)):
        # Some APIs use 0 for OK
        if int(code) == 0:
            return True
        # Some might use HTTP-like codes
        if int(code) == 200:
            return True

    err = _extract_attr(resp, ("errorMessage", "error", "err", "message", "msg"))
    if err:
        return False

    # As a last resort: assume "no error field" means success.
    return True


class Cd2Error(RuntimeError):
    """CD2 integration error (human-meaningful message in .args[0])."""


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

    # Optional: some gRPC builds require cloud identity to list offline files.
    cloud_name: str = ""
    cloud_account_id: str = ""


def _norm_path(p: str) -> str:
    p = (p or "").strip()
    if not p:
        return "/"
    if not p.startswith("/"):
        p = "/" + p
    # remove trailing slash except root
    if len(p) > 1 and p.endswith("/"):
        p = p[:-1]
    return p


def _split_parts(path: str) -> list[str]:
    path = _norm_path(path)
    if path == "/":
        return []
    return [x for x in path.split("/") if x]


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


def _set_best_effort(msg: Any, field: str, value: Any) -> bool:
    """Set a protobuf field if it exists and is compatible."""

    try:
        desc = msg.DESCRIPTOR  # type: ignore[attr-defined]
    except Exception:
        return False

    fd = None
    for f in getattr(desc, "fields", []):
        if f.name == field:
            fd = f
            break
    if fd is None:
        return False

    try:
        cur = getattr(msg, field)
        if getattr(fd, "label", None) == fd.LABEL_REPEATED:
            if value is None:
                return True
            if isinstance(value, (list, tuple, set)):
                cur.extend(list(value))
            else:
                cur.append(value)
            return True

        setattr(msg, field, value)
        return True
    except Exception:
        return False


def _grpc_metadata(cfg: Cd2Config) -> list[tuple[str, str]]:
    token = (cfg.token or "").strip()
    if not token:
        return []

    # grpc metadata keys must be lowercase
    return [("authorization", f"Bearer {token}")]


def _iter_public_callables(obj: Any) -> list[str]:
    """Return a stable list of callable public attribute names."""

    out: list[str] = []
    try:
        for n in dir(obj):
            if n.startswith("_"):
                continue
            try:
                v = getattr(obj, n)
            except Exception:
                continue
            if callable(v):
                out.append(n)
    except Exception:
        return []
    return sorted(set(out))


def _extract_attr(obj: Any, names: tuple[str, ...]) -> Any:
    """Best-effort attribute/key extraction.

    Supports both protobuf message objects (attr access) and dict responses
    returned by some CloudAPI helpers.
    """

    if obj is None:
        return None

    # dict payloads (cloudapi)
    if isinstance(obj, dict):
        for n in names:
            if n in obj and obj.get(n) is not None:
                return obj.get(n)
        return None

    # protobuf / plain objects (grpc)
    for n in names:
        if hasattr(obj, n):
            v = getattr(obj, n)
            if v is not None:
                return v
    return None


def _find_in_list(resp: Any, task_id: str) -> Any | None:
    from integrations import cd2_task_flow

    return cd2_task_flow.find_in_list(resp, task_id)


def _norm_task_info(resp: Any) -> dict[str, Any]:
    from integrations import cd2_task_flow

    return cd2_task_flow.normalize_task_info(resp)


def extract_btih(magnet: str) -> str:
    return _extract_btih(magnet)


def response_is_success(resp: Any) -> bool:
    return _resp_is_success(resp)


def normalize_path(path: str) -> str:
    return _norm_path(path)


def set_best_effort(msg: Any, field: str, value: Any) -> bool:
    return _set_best_effort(msg, field, value)


def get_pb2() -> tuple[Any, Any]:
    return _get_pb2()


def iter_public_callables(obj: Any) -> list[str]:
    return _iter_public_callables(obj)


def extract_attr(obj: Any, names: tuple[str, ...]) -> Any:
    return _extract_attr(obj, names)


class Cd2Client:
    def __init__(self, cfg: Cd2Config):
        self.cfg = cfg
        self._client: Any = None
        self._grpc_channel: Any = None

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
        """Really list the default dir (or "/") once; raises Cd2Error with a human-readable reason."""

        from integrations import cd2_transport

        return await cd2_transport.probe_root(self, self.cfg.default_dir or "/")

    async def _find_file_by_path(self, parent_path: str, name: str) -> Any:
        CloudDrive_pb2, _ = _get_pb2()
        Req = getattr(CloudDrive_pb2, "FindFileByPathRequest", None)
        if Req is None:
            raise Cd2Error("CD2 proto 缺少 FindFileByPathRequest")

        req = Req()
        _set_best_effort(req, "parentPath", _norm_path(parent_path))
        _set_best_effort(req, "path", str(name))

        last_err: Exception | None = None
        for rpc in ("FindFileByPath", "FindFileByPath2", "FindFile", "GetFileByPath"):
            try:
                return await self._call_rpc(rpc, req)
            except Exception as e:
                last_err = e
                continue
        raise Cd2Error(f"CD2.FindFileByPath 失败：{last_err}")

    def _file_to_dict(self, obj: Any, full_path: str) -> dict[str, Any]:
        fid = _extract_attr(obj, ("id", "fileId", "file_id", "fid"))
        name = _extract_attr(obj, ("name", "fileName", "filename"))
        is_dir = _extract_attr(obj, ("isDir", "is_dir", "dir"))
        file_type = _extract_attr(obj, ("fileType", "type"))

        # Best-effort determine directory
        is_dir_bool: bool
        if isinstance(is_dir, bool):
            is_dir_bool = is_dir
        elif isinstance(is_dir, str):
            is_dir_bool = is_dir.strip().lower() in {"1", "true", "yes", "y", "on"}
        elif isinstance(file_type, (int, float, str)):
            # many protos use 1=folder
            try:
                is_dir_bool = int(str(file_type).strip()) == 1
            except (TypeError, ValueError):
                is_dir_bool = False
        else:
            is_dir_bool = True if full_path == "/" else False

        return {
            "ok": True,
            "id": str(fid) if fid is not None else "",
            "name": str(name) if name is not None else full_path.rsplit("/", 1)[-1],
            "path": full_path,
            "is_dir": is_dir_bool,
            "raw": obj,
        }

    async def stat(self, path: str) -> dict[str, Any]:
        await self.aconnect()
        path = _norm_path(path)
        if path == "/":
            # Root always exists.
            return {"ok": True, "id": "", "name": "/", "path": "/", "is_dir": True}

        parts = _split_parts(path)
        parent = "/"
        cur_obj: Any | None = None

        for seg in parts:
            cur_obj = await self._find_file_by_path(parent, seg)
            parent = _norm_path(parent + "/" + seg)

        return self._file_to_dict(cur_obj, path)

    async def _stat_soft(self, path: str) -> Optional[dict[str, Any]]:
        try:
            return await self.stat(path)
        except Exception:
            return None

    async def _mkdir_one(self, full_path: str) -> None:
        """Create one directory (its parent must already exist)."""

        CloudDrive_pb2, _ = _get_pb2()
        Req = getattr(CloudDrive_pb2, "CreateFolderRequest", None)
        if Req is None:
            raise Cd2Error("CD2 proto 缺少 CreateFolderRequest")

        full_path = _norm_path(full_path)
        if full_path in ("", "/"):
            return

        parent, name = full_path.rsplit("/", 1)
        parent = _norm_path(parent or "/")
        name = name.strip()
        if not name:
            return

        req = Req()

        # Runtime-verified fields: parentPath + folderName
        if not _set_best_effort(req, "parentPath", parent):
            _set_best_effort(req, "parent_path", parent)
        if not _set_best_effort(req, "folderName", name):
            _set_best_effort(req, "folder_name", name)

        last_err: Exception | None = None
        for rpc in ("CreateFolder", "CreateFolderByPath", "Mkdir", "MakeDir"):
            try:
                await self._call_rpc(rpc, req)
                return
            except Exception as e:
                last_err = e
                continue

        raise Cd2Error(f"CD2.MKDIR 失败：path={full_path} err={last_err}")

    async def mkdirp(self, path: str) -> None:
        """Ensure directory exists (mkdir -p)."""

        path = _norm_path(path)
        if path in ("", "/"):
            return

        parts = _split_parts(path)
        cur = "/"
        for seg in parts:
            cur = _norm_path(cur + "/" + seg)
            info = await self._stat_soft(cur)
            if info is not None:
                continue
            # create
            await self._mkdir_one(cur)

    async def ensure_dir(self, path: str) -> None:
        if not self.cfg.auto_mkdir:
            return
        await self.mkdirp(path)

    async def add_offline(self, magnet: str, save_path: str, title: str = "") -> dict[str, Any]:
        from integrations import cd2_offline_flow

        return await cd2_offline_flow.add_offline(self, magnet, save_path, title)

    def _build_add_offline_out(self, resp: Any) -> dict[str, Any]:
        from integrations import cd2_offline_flow

        return cd2_offline_flow.build_add_offline_out(resp)

    async def _add_offline_cloudapi(self, magnet: str, save_path: str, title: str) -> Any:
        from integrations import cd2_offline_flow

        return await cd2_offline_flow.add_offline_cloudapi(self, magnet, save_path, title)

    async def get_download_task(self, task_id: str) -> dict[str, Any]:
        from integrations import cd2_task_flow

        return await cd2_task_flow.get_download_task(self, task_id)

    async def _get_task_via_proto(self, task_id: str) -> dict[str, Any]:
        from integrations import cd2_task_flow

        return await cd2_task_flow.get_task_via_proto(self, task_id)
