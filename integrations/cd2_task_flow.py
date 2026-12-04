from __future__ import annotations

import inspect
import math
from typing import Any, Iterable

from integrations import cd2_client as core

_TASK_ID_FIELDS = (
    "taskId",
    "id",
    "task_id",
    "fileId",
    "file_id",
    "infoHash",
    "info_hash",
)
_LIST_CONTAINER_NAMES = (
    "items",
    "tasks",
    "list",
    "data",
    "downloads",
    "files",
    "offlineFiles",
    "offline_files",
    "rows",
    "entries",
    "records",
)
_DIRECT_TASK_RPCS = (
    "GetDownloadTask",
    "GetOfflineTask",
    "QueryTask",
    "GetTask",
    "GetDownloadTasks",
    "ListDownloadTasks",
    "ListTasks",
)
_LIST_TASK_RPCS = ("ListAllOfflineFiles", "GetDownloadFileList", "ListOfflineFilesByPath")


def _normalize_identifier(value: Any) -> str:
    text = str(value or "").strip()
    return text.lower() if text else ""


def _matches_identifier(candidate: Any, target: str) -> bool:
    current = _normalize_identifier(candidate)
    if not current:
        return False
    return True if not target else current == target


def _iter_container_values(resp: Any) -> Iterable[Any]:
    for name in _LIST_CONTAINER_NAMES:
        if isinstance(resp, dict):
            seq = resp.get(name)
        else:
            seq = getattr(resp, name, None)
        if seq is None:
            continue
        yield name, seq


def _iter_sequence(seq: Any, *, label: str) -> Iterable[Any]:
    try:
        for item in seq:
            yield item
    except Exception:
        core.log.warn_once(
            "⚠️ CD2 响应解析异常：遍历候选列表失败，已跳过该容器并继续尝试其他结构（不影响主流程）。",
            key="cd2:_find_by_id:container_iter",
            container=label,
            exc_info=True,
        )


def _iter_response_items(resp: Any) -> Iterable[Any]:
    for label, seq in _iter_container_values(resp):
        yield from _iter_sequence(seq, label=label)
    if isinstance(resp, (dict, str, bytes)):
        return
    try:
        yield from resp
    except Exception:
        core.log.warn_once(
            "⚠️ CD2 响应解析异常：遍历响应对象失败，已按未知结构处理（不影响主流程）。",
            key="cd2:_find_by_id:resp_iter",
            exc_info=True,
        )


def _extract_task_identifier(item: Any) -> Any:
    return core._extract_attr(item, _TASK_ID_FIELDS) or ""


def find_in_list(resp: Any, task_id: str) -> Any | None:
    if resp is None:
        return None
    target = _normalize_identifier(task_id)
    for item in _iter_response_items(resp):
        if _matches_identifier(_extract_task_identifier(item), target):
            return item
    return None


def _normalize_status(raw_status: Any) -> str:
    if isinstance(raw_status, str):
        text = raw_status.strip().lower()
        if any(key in text for key in ("success", "complete", "completed", "done", "finish", "finished")):
            return "success"
        if any(key in text for key in ("fail", "failed", "error")):
            return "failed"
        if any(key in text for key in ("run", "downloading", "running", "active")):
            return "running"
        if any(key in text for key in ("pend", "wait", "queue")):
            return "pending"
        return "unknown"
    if isinstance(raw_status, (int, float)):
        return {
            0: "pending",
            1: "running",
            2: "success",
            3: "failed",
            4: "pending",
        }.get(int(raw_status), "unknown")
    return "unknown"


def _normalize_progress(raw_progress: Any) -> int | None:
    if raw_progress is None:
        return None
    try:
        progress = float(raw_progress)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(progress):
        return None
    if 0.0 <= progress <= 1.0:
        progress *= 100
    return max(0, min(int(round(progress)), 100))


def normalize_task_info(resp: Any) -> dict[str, Any]:
    if resp is None:
        return {"ok": True, "status": "unknown"}
    raw_status = core._extract_attr(resp, ("status", "state", "taskStatus", "task_state", "task_status"))
    raw_progress = core._extract_attr(
        resp,
        ("progress", "percent", "percentage", "rate", "percentDone", "percent_done", "percendDone"),
    )
    error = core._extract_attr(resp, ("error", "errorMsg", "errorMessage", "err", "message", "msg"))
    result_paths = core._extract_attr(resp, ("resultPaths", "result_paths", "paths", "savePath", "save_path"))

    out: dict[str, Any] = {"ok": True, "status": _normalize_status(raw_status)}
    progress = _normalize_progress(raw_progress)
    if progress is not None:
        out["progress"] = progress
    if error:
        out["error"] = str(error)
    if result_paths is not None:
        out["result_paths"] = result_paths
    return out


async def _call_task_method(fn: Any, task_id: str) -> Any | None:
    try:
        result = fn(task_id, async_=True)  # type: ignore[misc]
    except TypeError:
        try:
            result = fn(task_id=task_id, async_=True)  # type: ignore[misc]
        except Exception:
            return None
    except Exception:
        return None
    return await result if inspect.isawaitable(result) else result


async def _call_list_method(fn: Any) -> Any | None:
    try:
        result = fn(async_=True)  # type: ignore[misc]
    except TypeError:
        try:
            result = fn()  # type: ignore[misc]
        except Exception:
            return None
    except Exception:
        return None
    return await result if inspect.isawaitable(result) else result


async def _get_cloudapi_task(client: Any, task_id: str) -> dict[str, Any] | None:
    download_tasklist = getattr(client._client, "download_tasklist", None)
    if download_tasklist is None:
        return None

    for name in ("get", "get_task", "task", "query", "find"):
        fn = getattr(download_tasklist, name, None)
        if fn is None:
            continue
        resp = await _call_task_method(fn, task_id)
        if resp is not None:
            return normalize_task_info(resp)

    for name in ("list", "list_all", "all", "iter"):
        fn = getattr(download_tasklist, name, None)
        if fn is None:
            continue
        resp = await _call_list_method(fn)
        found = find_in_list(resp, task_id)
        if found is not None:
            return normalize_task_info(found)
    return None


def _build_task_request(pb2: Any, task_id: str) -> Any | None:
    for cls_name in ("GetTaskRequest", "QueryTaskRequest", "GetDownloadTaskRequest", "GetOfflineTaskRequest"):
        cls = getattr(pb2, cls_name, None)
        if cls is None:
            continue
        req = cls()
        if core._set_best_effort(req, "taskId", task_id) or core._set_best_effort(req, "id", task_id) or core._set_best_effort(req, "task_id", task_id):
            return req
    empty_cls = getattr(pb2, "Empty", None)
    return empty_cls() if empty_cls is not None else None


async def _query_rpcs(client: Any, req: Any | None, task_id: str, rpc_names: tuple[str, ...], *, allow_none_req: bool = False) -> dict[str, Any] | None:
    last_error: Exception | None = None
    for rpc_name in rpc_names:
        try:
            resp = await client._call_rpc(rpc_name, None if allow_none_req else req)
        except Exception as first_error:
            last_error = first_error
            if not allow_none_req:
                continue
            try:
                resp = await client._call_rpc(rpc_name, req)
            except Exception as second_error:
                last_error = second_error
                continue
        found = find_in_list(resp, task_id)
        return normalize_task_info(found if found is not None else resp)
    if last_error is not None:
        return None
    return None


async def _query_offline_file_list_all(client: Any, pb2: Any, task_id: str) -> dict[str, Any] | None:
    request_cls = getattr(pb2, "OfflineFileListAllRequest", None)
    if request_cls is None:
        return None
    req = request_cls()
    core._set_best_effort(req, "cloudName", client.cfg.cloud_name or "")
    core._set_best_effort(req, "cloudAccountId", client.cfg.cloud_account_id or "")
    core._set_best_effort(req, "page", 1)
    return await _query_rpcs(client, req, task_id, ("OfflineFileListAll", "OfflineFileList", "OfflineFileListAllV2"))


async def get_task_via_proto(client: Any, task_id: str) -> dict[str, Any]:
    pb2, _grpc = core._get_pb2()
    req = _build_task_request(pb2, task_id)
    direct_result = await _query_rpcs(client, req, task_id, _DIRECT_TASK_RPCS)
    if direct_result is not None:
        return direct_result
    list_result = await _query_rpcs(client, req, task_id, _LIST_TASK_RPCS, allow_none_req=True)
    if list_result is not None:
        return list_result
    offline_result = await _query_offline_file_list_all(client, pb2, task_id)
    if offline_result is not None:
        return offline_result

    hint = ""
    if getattr(pb2, "OfflineFileListAllRequest", None) is not None:
        if not (client.cfg.cloud_name or "").strip() or not (client.cfg.cloud_account_id or "").strip():
            hint = "（提示：该 CD2 gRPC 版本可能需要配置 cloud_name / cloud_account_id 才能查询离线任务）"
    raise core.Cd2Error(f"无法通过 CD2 RPC 查询任务：task_id={task_id} err=None {hint}")


async def get_download_task(client: Any, task_id: str) -> dict[str, Any]:
    await client.aconnect()
    normalized_task_id = str(task_id or "").strip()
    if not normalized_task_id:
        raise core.Cd2Error("task_id_required")

    mode = (client.cfg.mode or "cloudapi").strip().lower() or "cloudapi"
    if mode == "cloudapi":
        try:
            cloudapi_result = await _get_cloudapi_task(client, normalized_task_id)
            if cloudapi_result is not None:
                return cloudapi_result
        except Exception as e:
            core.log.warn(
                "CD2 任务列表探测失败：%s。建议：检查 CloudDrive2 服务连通性与鉴权配置；本次将继续走协议兜底获取任务详情。",
                f"{type(e).__name__}: {str(e)[:120]}",
                exc_info=True,
            )
    return await get_task_via_proto(client, normalized_task_id)
