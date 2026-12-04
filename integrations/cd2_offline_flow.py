from __future__ import annotations

from typing import Any

from integrations import cd2_client as core
from integrations import cd2_task_flow


def _require_magnet(magnet: str) -> str:
    normalized = (magnet or "").strip()
    if not normalized:
        raise core.Cd2Error("magnet_required")
    return normalized


def _resolve_save_path(client: Any, save_path: str) -> str:
    return core.normalize_path(save_path or client.cfg.default_dir or "/")


async def _ensure_directory(client: Any, save_path: str) -> None:
    if client.cfg.auto_mkdir:
        await client.mkdirp(save_path)


# 这几种错误说明请求没过 CD2 的鉴权或根本没送到：离线列表一样查不了，直接报
_NOT_PROCESSED_CODES = frozenset({"UNAUTHENTICATED", "PERMISSION_DENIED", "UNAVAILABLE"})


async def _rejection_reason(client: Any, btih: str, save_path: str, error_message: str) -> str | None:
    """None when the task is already in CD2's offline list (an earlier submit went through, or a duplicate); otherwise the reason."""

    reason = error_message.strip() or "未返回原因"
    try:
        found = await cd2_task_flow.find_offline_task(client, btih, save_path)
    except core.Cd2Error as exc:
        return f"{reason}（核对离线列表也失败了：{exc}）"
    return None if found is not None else reason


async def add_offline(client: Any, magnet: str, save_path: str, title: str = "") -> dict[str, Any]:
    """AddOfflineFiles only answers success/errorMessage, so the magnet's btih is the task id used for polling.

    `title` is accepted for callers' compatibility; CD2's request has no title field.
    """

    normalized_magnet = _require_magnet(magnet)
    btih = core.extract_btih(normalized_magnet)
    if not btih:
        raise core.Cd2Error("cd2_missing_task_id：磁力链接里没有 btih，提交后无法在离线列表里找到它")
    normalized_save_path = _resolve_save_path(client, save_path)
    await _ensure_directory(client, normalized_save_path)

    pb2, _pb2_grpc = core.get_pb2()
    req = pb2.AddOfflineFileRequest(urls=normalized_magnet, toFolder=normalized_save_path)
    try:
        resp = await client._call_rpc("AddOfflineFiles", req)
    except core.Cd2RpcError as exc:
        # CD2 把 115 的拒绝（比如「任务已存在」code 10008）当 gRPC 错误 INTERNAL 回来，超时时任务也可能已经建上：
        # 和 success=false 一样，先看离线列表里有没有这个任务
        cd2_task_flow.forget_offline_lists(client)
        if exc.code in _NOT_PROCESSED_CODES:
            raise
        rpc_reason = await _rejection_reason(client, btih, normalized_save_path, str(exc))
        if rpc_reason is not None:
            raise core.Cd2RpcError(rpc_reason, code=exc.code) from exc
        return {"ok": True, "task_id": btih}
    cd2_task_flow.forget_offline_lists(client)
    if resp.success:
        return {"ok": True, "task_id": btih}

    reason = await _rejection_reason(client, btih, normalized_save_path, str(resp.errorMessage or ""))
    if reason is not None:
        raise core.Cd2Error(f"CD2 拒绝了离线下载：{reason}")
    return {"ok": True, "task_id": btih}
