from __future__ import annotations

import asyncio
import inspect
from typing import Any

from integrations import cd2_client as core


def _resolve_mode(cfg: core.Cd2Config) -> str:
    mode = (cfg.mode or "cloudapi").strip().lower() or "cloudapi"
    return mode if mode in {"cloudapi", "grpc"} else "cloudapi"


def _build_cloudapi_client(cfg: core.Cd2Config, clouddrive: Any) -> Any:
    if not cfg.base_url:
        raise core.Cd2Error("未配置 CD2 Base URL（例如 http://127.0.0.1:19798）")
    if not cfg.username or not cfg.password:
        raise core.Cd2Error("CD2 CloudAPI 模式需要用户名/密码（CloudDrive2 登录账号）")
    return clouddrive.CloudDriveClient(cfg.base_url, cfg.username, cfg.password)


def _normalize_grpc_addr(cfg: core.Cd2Config) -> str:
    addr = (cfg.grpc_addr or "").strip()
    if not addr:
        base = (cfg.base_url or "").strip()
        if "://" in base:
            base = base.split("://", 1)[1]
        addr = base
    addr = addr.strip()
    if "://" in addr:
        addr = addr.split("://", 1)[1]
    addr = addr.split("/", 1)[0].rstrip("/")
    if not addr:
        raise core.Cd2Error("未配置 CD2 gRPC 地址（例如 127.0.0.1:19798）")
    return addr


def _build_grpc_stubs(pb2_grpc: Any, channel: Any) -> dict[str, Any]:
    stubs: dict[str, Any] = {}
    for attr in dir(pb2_grpc):
        if not attr.endswith("Stub"):
            continue
        cls = getattr(pb2_grpc, attr, None)
        if cls is None:
            continue
        try:
            stubs[attr] = cls(channel)
        except Exception:
            continue
    if stubs:
        return stubs
    return {"CloudDriveFileSrvStub": pb2_grpc.CloudDriveFileSrvStub(channel)}


def connect_client(client: Any) -> Any:
    clouddrive = core._ensure_dep()
    cfg = client.cfg
    mode = _resolve_mode(cfg)
    if mode == "cloudapi":
        client._client = _build_cloudapi_client(cfg, clouddrive)
        return client._client

    _pb2, pb2_grpc = core._get_pb2()
    try:
        import grpc  # type: ignore
    except Exception as e:  # pragma: no cover - 运行时依赖检查
        raise core.Cd2Error("缺少 grpc 依赖：请安装 grpcio") from e

    if not (cfg.token or "").strip():
        raise core.Cd2Error("CD2 gRPC 模式需要 Token（请在 UI 配置里填写）")

    channel = grpc.insecure_channel(_normalize_grpc_addr(cfg))
    client._grpc_channel = channel
    client._client = (_build_grpc_stubs(pb2_grpc, channel), _pb2, core._grpc_metadata(cfg))
    return client._client


async def _call_cloudapi_rpc(client: Any, rpc_name: str, req: Any | None) -> Any:
    fn = getattr(client._client, rpc_name, None)
    if fn is None:
        raise AttributeError(rpc_name)
    try:
        sig = inspect.signature(fn)
        supports_async = "async_" in sig.parameters or any(param.kind == inspect.Parameter.VAR_KEYWORD for param in sig.parameters.values())
    except (TypeError, ValueError):
        supports_async = True
    if supports_async:
        result = fn(async_=True) if req is None else fn(req, async_=True)  # type: ignore[misc]
    else:
        result = fn() if req is None else fn(req)  # type: ignore[misc]
    if inspect.isawaitable(result):
        return await result
    return result


def _find_grpc_callable(stubs: dict[str, Any], rpc_name: str) -> Any:
    for _stub_name, stub in (stubs or {}).items():
        fn = getattr(stub, rpc_name, None)
        if fn is not None:
            return fn
    raise AttributeError(rpc_name)


async def _call_grpc_rpc(client: Any, rpc_name: str, req: Any | None) -> Any:
    stubs, _pb2, metadata = client._client  # type: ignore[misc]
    fn = _find_grpc_callable(stubs, rpc_name)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None,
        lambda: fn(req, metadata=metadata) if req is not None else fn(metadata=metadata),
    )


async def call_rpc(client: Any, rpc_name: str, req: Any | None) -> Any:
    client._ensure()
    mode = _resolve_mode(client.cfg)
    if mode == "cloudapi":
        return await _call_cloudapi_rpc(client, rpc_name, req)
    return await _call_grpc_rpc(client, rpc_name, req)
