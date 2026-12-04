from __future__ import annotations

import asyncio
import inspect
from typing import Any

from integrations import cd2_client as core

# 两个超时都只约束单次 RPC：连通性测试读首包、CloudAPI 登录取 Token。
PROBE_TIMEOUT_SEC = 10.0
LOGIN_TIMEOUT_SEC = 10.0


def _resolve_mode(cfg: core.Cd2Config) -> str:
    mode = (cfg.mode or "cloudapi").strip().lower() or "cloudapi"
    return mode if mode in {"cloudapi", "grpc"} else "cloudapi"


def _build_cloudapi_client(cfg: core.Cd2Config, clouddrive: Any) -> Any:
    if not cfg.base_url:
        raise core.Cd2Error("未配置 CD2 Base URL（例如 http://127.0.0.1:19798）")
    if not cfg.username or not cfg.password:
        raise core.Cd2Error("CD2 CloudAPI 模式需要用户名/密码（CloudDrive2 登录账号）")
    # 不把账号传给构造函数：库会在 __init__ 里同步 GetToken（无超时、不看 success），改由 _login_cloudapi 处理。
    return clouddrive.CloudDriveClient(cfg.base_url)


def _rpc_error_code_name(exc: Any) -> str:
    try:
        return str(exc.code().name)
    except (AttributeError, TypeError, ValueError):
        return "UNKNOWN"


def _rpc_error_details(exc: Any) -> str:
    try:
        return str(exc.details() or "").strip()
    except (AttributeError, TypeError, ValueError):
        return str(exc).strip()


def _describe_rpc_error(exc: Any, *, mode: str, addr: str, timeout: float, path: str = "") -> str:
    code = _rpc_error_code_name(exc)
    if code in {"UNAUTHENTICATED", "PERMISSION_DENIED"}:
        if mode == "grpc":
            return "CD2 拒绝了这个 Token：Token 无效、已过期或权限不够，请在 CloudDrive2 里重新生成 API Token"
        return "CD2 拒绝了这次登录：用户名或密码不对，或账号没有权限"
    if code == "UNAVAILABLE":
        return f"连不上 CD2（{addr}）：请检查地址、端口，以及 CD2 是否在运行、网络是否可达"
    if code == "DEADLINE_EXCEEDED":
        return f"CD2 在 {timeout:g} 秒内没有响应（超时）：请检查地址是否填对、网络是否通畅"
    target = f"读取 {path} 时" if path else ""
    return f"CD2 {target}返回错误 {code}：{_rpc_error_details(exc)[:200]}"


def _login_cloudapi(cli: Any, cfg: core.Cd2Config) -> None:
    import grpc  # type: ignore

    pb2, _pb2_grpc = core._get_pb2()
    req = pb2.GetTokenRequest(userName=cfg.username, password=cfg.password)
    try:
        reply = cli.stub.GetToken(req, timeout=LOGIN_TIMEOUT_SEC)
    except grpc.RpcError as exc:
        reason = _describe_rpc_error(exc, mode="cloudapi", addr=cfg.base_url, timeout=LOGIN_TIMEOUT_SEC)
        raise core.Cd2Error(f"CD2 登录失败：{reason}") from exc
    token = str(getattr(reply, "token", "") or "")
    if not getattr(reply, "success", False) or not token:
        reason = str(getattr(reply, "errorMessage", "") or "").strip() or "CD2 没有返回 Token，请检查用户名和密码"
        raise core.Cd2Error(f"CD2 登录失败：{reason}")
    cli.metadata[:] = [("authorization", f"Bearer {token}")]


def _open_cloudapi_client(cfg: core.Cd2Config, clouddrive: Any) -> Any:
    cli = _build_cloudapi_client(cfg, clouddrive)
    try:
        _login_cloudapi(cli, cfg)
    except BaseException:
        cli.close()
        raise
    return cli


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
        # 登录成功后才挂到 client 上，避免半连接（无 Token）的客户端被后续调用复用。
        client._client = _open_cloudapi_client(cfg, clouddrive)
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


def _probe_target(client: Any) -> tuple[Any, Any, list[tuple[str, str]], str]:
    """Return (GetSubFiles, pb2, metadata, addr) for the connected client."""

    if _resolve_mode(client.cfg) == "cloudapi":
        cli = client._client
        pb2, _pb2_grpc = core._get_pb2()
        return cli.stub.GetSubFiles, pb2, list(cli.metadata), str(client.cfg.base_url or "")
    stubs, pb2, metadata = client._client  # type: ignore[misc]
    return _find_grpc_callable(stubs, "GetSubFiles"), pb2, metadata, _normalize_grpc_addr(client.cfg)


def _first_reply(call: Any) -> Any:
    try:
        return next(iter(call), None)
    finally:
        cancel = getattr(call, "cancel", None)
        if callable(cancel):
            cancel()


async def probe_root(client: Any, path: str = "/") -> dict[str, Any]:
    """真正发一次 GetSubFiles 并读到首包：地址、鉴权、目录三者都对才算通过。"""

    import grpc  # type: ignore

    await client.aconnect()
    target = core.normalize_path(path)
    get_sub_files, pb2, metadata, addr = _probe_target(client)
    timeout = PROBE_TIMEOUT_SEC
    req = pb2.ListSubFileRequest(path=target)
    try:
        await asyncio.to_thread(lambda: _first_reply(get_sub_files(req, metadata=metadata, timeout=timeout)))
    except grpc.RpcError as exc:
        reason = _describe_rpc_error(exc, mode=_resolve_mode(client.cfg), addr=addr, timeout=timeout, path=target)
        raise core.Cd2Error(reason) from exc
    return {"ok": True, "path": target}


async def call_rpc(client: Any, rpc_name: str, req: Any | None) -> Any:
    await client.aconnect()
    mode = _resolve_mode(client.cfg)
    if mode == "cloudapi":
        return await _call_cloudapi_rpc(client, rpc_name, req)
    return await _call_grpc_rpc(client, rpc_name, req)
