from __future__ import annotations

import inspect
from typing import Any, Iterable

from integrations import cd2_client as core

_PATH_FIELD_NAMES = ("savePath", "save_path", "path", "dirPath", "dir_path", "folderPath", "folder_path")
_TITLE_FIELD_NAMES = ("title", "name", "displayName", "display_name")
_TASK_ID_FIELDS = (
    "taskId",
    "taskID",
    "task_id",
    "downloadTaskId",
    "downloadTaskID",
    "download_task_id",
    "id",
    "fileId",
    "file_id",
    "infoHash",
    "info_hash",
)


def _normalized_mode(client: Any) -> str:
    mode = (client.cfg.mode or "cloudapi").strip().lower() or "cloudapi"
    return mode if mode in {"cloudapi", "grpc"} else "cloudapi"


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


def _apply_known_url_fields(req: Any, magnet: str) -> bool:
    return (
        core.set_best_effort(req, "urls", [magnet])
        or core.set_best_effort(req, "url", magnet)
        or core.set_best_effort(req, "magnet", magnet)
        or core.set_best_effort(req, "links", [magnet])
        or core.set_best_effort(req, "link", magnet)
        or core.set_best_effort(req, "uris", [magnet])
    )


def _probe_string_field(req: Any, magnet: str, *, keywords: tuple[str, ...]) -> bool:
    try:
        for field in getattr(req.DESCRIPTOR, "fields", []):
            name = str(getattr(field, "name", "")).lower()
            if not name or not any(keyword in name for keyword in keywords):
                continue
            if getattr(field, "label", None) == field.LABEL_REPEATED:
                getattr(req, field.name).append(magnet)
                return True
            if getattr(field, "type", None) == field.TYPE_STRING:
                setattr(req, field.name, magnet)
                return True
    except Exception:
        core.log.warn_once(
            "⚠️ CD2 请求构建异常：URL 字段自动探测失败，已继续使用兼容模式（可能影响部分版本）。",
            key="cd2:build_req:url_probe",
            exc_info=True,
        )
    return False


def _apply_url_fields(req: Any, magnet: str) -> bool:
    if _apply_known_url_fields(req, magnet):
        return True
    return _probe_string_field(req, magnet, keywords=("url", "uri", "magnet", "link"))


def _apply_known_path_fields(req: Any, save_path: str) -> None:
    for field_name in _PATH_FIELD_NAMES:
        core.set_best_effort(req, field_name, save_path)


def _probe_path_field(req: Any, save_path: str) -> None:
    try:
        if any(hasattr(req, field_name) for field_name in _PATH_FIELD_NAMES):
            return
        for field in getattr(req.DESCRIPTOR, "fields", []):
            name = str(getattr(field, "name", "")).lower()
            if not name or not any(keyword in name for keyword in ("path", "dir", "save", "folder")):
                continue
            if getattr(field, "type", None) == field.TYPE_STRING:
                setattr(req, field.name, save_path)
                return
    except Exception:
        core.log.warn_once(
            "⚠️ CD2 请求构建异常：保存路径字段自动探测失败，已继续使用兼容模式（可能影响部分版本）。",
            key="cd2:build_req:path_probe",
            exc_info=True,
        )


def _apply_title_fields(req: Any, title: str) -> None:
    if not title:
        return
    for field_name in _TITLE_FIELD_NAMES:
        core.set_best_effort(req, field_name, title)


def _build_grpc_request(req_cls: Any, magnet: str, save_path: str, title: str) -> Any | None:
    try:
        req = req_cls()
    except Exception:
        return None
    if not _apply_url_fields(req, magnet):
        return None
    _apply_known_path_fields(req, save_path)
    _probe_path_field(req, save_path)
    _apply_title_fields(req, title)
    return req


def _collect_request_classes(pb2: Any) -> list[Any]:
    classes: list[Any] = []
    for cls_name in ("AddOfflineFilesRequest", "AddOfflineFileRequest", "AddOfflineRequest"):
        req_cls = getattr(pb2, cls_name, None)
        if req_cls is not None:
            classes.append(req_cls)
    for name in dir(pb2):
        if not name.endswith("Request"):
            continue
        lowered = name.lower()
        if "offline" not in lowered and "magnet" not in lowered:
            continue
        if not any(keyword in lowered for keyword in ("add", "create", "submit", "download", "task")):
            continue
        req_cls = getattr(pb2, name, None)
        if req_cls is None or req_cls in classes:
            continue
        if getattr(req_cls, "DESCRIPTOR", None) is None:
            continue
        classes.append(req_cls)
    return classes


def _discover_dynamic_rpcs(client: Any) -> list[str]:
    names: set[str] = set()
    try:
        stubs, _pb2, _metadata = client._client
        for _stub_name, stub in (stubs or {}).items():
            for name in core.iter_public_callables(stub):
                lowered = name.lower()
                if "offline" in lowered and any(keyword in lowered for keyword in ("add", "create", "submit", "new")):
                    names.add(name)
    except Exception:
        core.log.warn_once(
            "⚠️ CD2 gRPC 能力探测失败：无法从 stub 枚举离线任务相关 RPC，将使用默认候选列表（不影响主流程）。",
            key="cd2:grpc:discover_rpcs",
            exc_info=True,
        )
    return sorted(names)


def _build_rpc_candidates(client: Any) -> list[str]:
    candidates = ["AddOfflineFiles", "AddOfflineFile", "AddOffline"]
    for name in _discover_dynamic_rpcs(client):
        if name not in candidates:
            candidates.append(name)
    return candidates


def _extract_task_id_from_nested(resp: Any) -> str:
    nested = core.extract_attr(resp, ("task", "data"))
    if nested is None:
        return ""
    task_id = core.extract_attr(nested, _TASK_ID_FIELDS)
    return str(task_id or "").strip()


def _extract_task_id_from_list(resp: Any) -> str:
    for field_name in ("taskIds", "task_ids", "ids"):
        values = core.extract_attr(resp, (field_name,))
        if isinstance(values, (list, tuple)) and values:
            return str(values[0] or "").strip()
    from integrations import cd2_task_flow

    found = cd2_task_flow.find_in_list(resp, "")
    if found is None:
        return ""
    return str(core.extract_attr(found, _TASK_ID_FIELDS) or "").strip()


def _has_explicit_failed_success_flag(resp: Any) -> bool:
    flag = core.extract_attr(resp, ("success", "ok", "succeed", "succeeded", "result"))
    if isinstance(flag, bool):
        return not flag
    if isinstance(flag, (int, float)):
        return int(flag) == 0
    if isinstance(flag, str):
        return flag.strip().lower() in {"0", "false", "no", "n", "off", "fail", "failed", "error"}
    return False


def build_add_offline_out(resp: Any) -> dict[str, Any]:
    if _has_explicit_failed_success_flag(resp):
        raise core.Cd2Error("cd2_add_offline_failed")

    task_id = str(core.extract_attr(resp, _TASK_ID_FIELDS) or "").strip()
    if not task_id:
        task_id = _extract_task_id_from_nested(resp)
    if not task_id:
        task_id = _extract_task_id_from_list(resp)
    if not task_id:
        raise core.Cd2Error("cd2_missing_task_id")

    out: dict[str, Any] = {"ok": True, "task_id": task_id}
    for key in ("message", "msg", "status"):
        if hasattr(resp, key):
            out[key] = getattr(resp, key)
    return out


async def _call_grpc_add_offline(client: Any, rpc_name: str, req_cls: Any, magnet: str, save_path: str, title: str) -> dict[str, Any] | None:
    req = _build_grpc_request(req_cls, magnet, save_path, title)
    if req is None:
        return None
    resp = await client._call_rpc(rpc_name, req)
    try:
        return build_add_offline_out(resp)
    except core.Cd2Error as e:
        if str(e) != "cd2_missing_task_id":
            raise
        btih = core.extract_btih(magnet)
        if btih and core.response_is_success(resp):
            return {"ok": True, "task_id": btih, "derived": "btih", "rpc": rpc_name}
        raise


def _describe_available_offline_rpcs(client: Any) -> list[str]:
    names: list[str] = []
    try:
        stubs, _pb2, _metadata = client._client
        for _stub_name, stub in (stubs or {}).items():
            for name in core.iter_public_callables(stub):
                if "offline" in name.lower() or "download" in name.lower():
                    names.append(name)
    except Exception:
        core.log.warn_once(
            "⚠️ CD2 gRPC 能力探测失败：无法枚举可用 RPC 列表（不影响主流程，仅影响错误提示丰富度）。建议：请检查 CD2 服务连通性/Token 配置，并查看 traceback。",
            key="cd2:grpc:list_existing_rpcs",
            exc_info=True,
        )
    return sorted(set(names))


async def _add_offline_grpc(client: Any, magnet: str, save_path: str, title: str) -> dict[str, Any]:
    pb2, _grpc = core.get_pb2()
    last_error: Exception | None = None
    last_rpc: str | None = None
    last_req: str | None = None
    meaningful_error: Exception | None = None
    meaningful_rpc: str | None = None
    meaningful_req: str | None = None

    for rpc_name in _build_rpc_candidates(client):
        for req_cls in _collect_request_classes(pb2):
            req_name = getattr(req_cls, "__name__", str(req_cls))
            try:
                result = await _call_grpc_add_offline(client, rpc_name, req_cls, magnet, save_path, title)
                if result is not None:
                    return result
            except Exception as e:
                last_error = e
                last_rpc = rpc_name
                last_req = req_name
                if not isinstance(e, AttributeError):
                    meaningful_error = e
                    meaningful_rpc = rpc_name
                    meaningful_req = req_name

    available_rpcs = _describe_available_offline_rpcs(client)
    hint = f"; available_rpc~={available_rpcs[:25]}" if available_rpcs else ""
    error = meaningful_error or last_error
    final_rpc_name = meaningful_rpc or last_rpc
    final_req_name = meaningful_req or last_req
    raise core.Cd2Error(f"CD2.ADD_OFFLINE 失败：last={error!r} rpc={final_rpc_name} req={final_req_name}{hint}")


def _candidate_cloudapi_objects(client: Any) -> list[tuple[str, Any]]:
    objs: list[tuple[str, Any]] = [("client", client._client)]
    for name in ("offline", "download", "download_task", "download_tasklist", "tasklist", "downloads"):
        obj = getattr(client._client, name, None)
        if obj is not None:
            objs.append((name, obj))
    return objs


def _iter_cloudapi_candidates(client: Any) -> Iterable[tuple[str, Any]]:
    seen: set[int] = set()
    for prefix, obj in _candidate_cloudapi_objects(client):
        for name in (
            "add_offline",
            "add_offline_files",
            "add_offline_file",
            "add_offline_task",
            "addOffline",
            "AddOffline",
            "submit_offline",
            "create_offline",
            "add",
            "create",
            "submit",
        ):
            fn = getattr(obj, name, None)
            if callable(fn) and id(fn) not in seen:
                seen.add(id(fn))
                yield f"{prefix}.{name}", fn

        for name in dir(obj):
            lowered = name.lower()
            if "offline" not in lowered or not any(keyword in lowered for keyword in ("add", "create", "submit")):
                continue
            fn = getattr(obj, name, None)
            if callable(fn) and id(fn) not in seen:
                seen.add(id(fn))
                yield f"{prefix}.{name}", fn


async def _call_cloudapi_payload_variants(fn: Any, payload: dict[str, Any]) -> Any | None:
    for kwargs in ({"async_": True}, {}):
        try:
            result = fn(payload, **kwargs)
            return await result if inspect.isawaitable(result) else result
        except TypeError:
            continue
    return None


def _iter_cloudapi_kw_variants(magnet: str, save_path: str, title: str) -> Iterable[dict[str, Any]]:
    for variant in (
        {"urls": [magnet], "savePath": save_path, "title": title},
        {"url": magnet, "savePath": save_path, "title": title},
        {"magnet": magnet, "save_path": save_path, "title": title},
        {"link": magnet, "path": save_path, "title": title},
        {"links": [magnet], "dirPath": save_path, "title": title},
    ):
        yield {key: value for key, value in variant.items() if value}


async def _call_cloudapi_kw_variants(fn: Any, magnet: str, save_path: str, title: str) -> Any | None:
    for kw in _iter_cloudapi_kw_variants(magnet, save_path, title):
        for kwargs in ({"async_": True, **kw}, kw):
            try:
                result = fn(**kwargs)
                return await result if inspect.isawaitable(result) else result
            except TypeError:
                continue
    return None


async def _call_cloudapi_positional_variants(fn: Any, magnet: str, save_path: str, title: str) -> Any:
    for args in ((magnet, save_path, title), (magnet, save_path), (magnet,)):
        for kwargs in ({"async_": True}, {}):
            try:
                result = fn(*args, **kwargs)
                return await result if inspect.isawaitable(result) else result
            except TypeError:
                continue
    raise TypeError("no_compatible_signature")


async def _call_cloudapi_candidate(fn: Any, magnet: str, save_path: str, title: str) -> Any:
    payload = {"urls": [magnet], "savePath": save_path}
    if title:
        payload["title"] = title
    payload_result = await _call_cloudapi_payload_variants(fn, payload)
    if payload_result is not None:
        return payload_result
    kw_result = await _call_cloudapi_kw_variants(fn, magnet, save_path, title)
    if kw_result is not None:
        return kw_result
    return await _call_cloudapi_positional_variants(fn, magnet, save_path, title)


async def add_offline_cloudapi(client: Any, magnet: str, save_path: str, title: str) -> Any:
    last_error: Exception | None = None
    last_label: str | None = None
    for label, fn in _iter_cloudapi_candidates(client):
        try:
            return await _call_cloudapi_candidate(fn, magnet, save_path, title)
        except Exception as e:
            last_error = e
            last_label = label
    if last_error is not None:
        raise core.Cd2Error(f"CD2 cloudapi AddOffline 失败({last_label})：{last_error!r}")
    raise core.Cd2Error("CD2 cloudapi 未找到可用的 AddOffline 接口（请改用 grpc 模式或升级 python-clouddrive2）")


async def add_offline(client: Any, magnet: str, save_path: str, title: str = "") -> dict[str, Any]:
    await client.aconnect()
    normalized_magnet = _require_magnet(magnet)
    normalized_save_path = _resolve_save_path(client, save_path)
    await _ensure_directory(client, normalized_save_path)

    if _normalized_mode(client) == "cloudapi":
        resp = await add_offline_cloudapi(client, normalized_magnet, normalized_save_path, title)
        return build_add_offline_out(resp)
    return await _add_offline_grpc(client, normalized_magnet, normalized_save_path, title)
