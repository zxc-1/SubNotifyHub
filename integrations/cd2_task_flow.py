"""Find a submitted CD2 offline task by btih.

CD2 has no "get task by id" RPC and AddOfflineFiles returns no id, so a task is matched by infoHash in
ListOfflineFilesByPath(save dir) first, then in ListAllOfflineFiles (the whole cloud account) when
cloud_name and cloud_account_id are configured.
"""

from __future__ import annotations

import base64
import math
import re
from typing import Any

from integrations import cd2_client as core

_MAX_LIST_ALL_PAGES = 20
_ALL_KEY = ":all"
# OfflineFileStatus: 0 INIT, 1 DOWNLOADING, 2 FINISHED, 3 ERROR, 4 UNKNOWN
_STATUS_MAP = {0: "pending", 1: "running", 2: "success", 3: "failed", 4: "pending"}
_FINISHED = 2
_ERROR_TEXT = "CD2 离线任务出错（OFFLINE_ERROR），详情请看 CloudDrive2 的离线下载列表"
_HEX40 = re.compile(r"[0-9a-fA-F]{40}")
_BASE32 = re.compile(r"[A-Za-z2-7]{32}")


def _info_hash_key(value: str) -> str:
    v = (value or "").strip()
    if _HEX40.fullmatch(v):
        return v.lower()
    if _BASE32.fullmatch(v):
        return base64.b32decode(v.upper()).hex()
    return v.lower()


def _item_key(item: Any) -> str:
    return _info_hash_key(item.infoHash or core.extract_btih(item.url))


async def _list_by_path(client: Any, path: str) -> list[Any]:
    pb2, _pb2_grpc = core.get_pb2()
    resp = await client._call_rpc("ListOfflineFilesByPath", pb2.FileRequest(path=path, forceRefresh=True))
    return list(resp.offlineFiles)


async def _list_all(client: Any) -> list[Any]:
    """Page through the whole account. Whether pages start at 0 or 1 is undocumented: follow pageNo, skip repeats, stop at totalCount."""

    pb2, _pb2_grpc = core.get_pb2()
    cfg = client.cfg
    items: list[Any] = []
    seen: set[str] = set()
    page = 0
    for _ in range(_MAX_LIST_ALL_PAGES):
        req = pb2.OfflineFileListAllRequest(cloudName=cfg.cloud_name, cloudAccountId=cfg.cloud_account_id, page=page)
        resp = await client._call_rpc("ListAllOfflineFiles", req)
        for item in resp.offlineFiles:
            key = _item_key(item)
            if key and key in seen:
                continue
            seen.add(key)
            items.append(item)
        total = int(resp.totalCount)
        if not total or len(items) >= total or (not resp.offlineFiles and items):
            return items
        page = max(page, int(resp.pageNo)) + 1
    core.log.warn_once(
        "⚠️ CD2 离线列表翻页到上限：已停止翻页，后面几页里的任务本轮查不到。建议：在 CloudDrive2 里清理已完成的离线任务。",
        key="cd2_list_all_page_cap",
        页数上限=_MAX_LIST_ALL_PAGES,
        已读条数=len(items),
    )
    return items


async def _offline_list(client: Any, key: str) -> list[Any]:
    cache: dict[str, list[Any]] = client._offline_lists
    if key not in cache:
        cache[key] = await (_list_all(client) if key == _ALL_KEY else _list_by_path(client, key))
    return cache[key]


def forget_offline_lists(client: Any) -> None:
    """Drop the per-client list cache so the next lookup sees freshly submitted tasks."""

    client._offline_lists.clear()


def _match(items: list[Any], btih: str) -> Any | None:
    target = _info_hash_key(btih)
    return next((item for item in items if _item_key(item) == target), None)


async def find_offline_task(client: Any, btih: str, save_path: str) -> Any | None:
    """The save dir's offline list first, then the whole account's when cloud_name and cloud_account_id are set."""

    cfg = client.cfg
    path = core.normalize_path(save_path or cfg.default_dir or "/")
    found = _match(await _offline_list(client, path), btih)
    if found is None and cfg.cloud_name and cfg.cloud_account_id:
        found = _match(await _offline_list(client, _ALL_KEY), btih)
    return found


def _percent(item: Any) -> int | None:
    if item.status == _FINISHED:
        return 100
    done = float(item.percendDone)
    if not math.isfinite(done):
        return None
    # percendDone 是 0..100 的百分数：官方文档没写单位，几个独立的客户端（peach 除以 100 当比例、
    # my-stash-toolbox 的说明写 0-100、galaxy3 直接加 % 显示）都这么用；小数直接舍去，免得没下完就显示 100
    return max(0, min(int(done), 100))


async def get_download_task(client: Any, task_id: str, *, save_path: str = "") -> dict[str, Any]:
    btih = str(task_id or "").strip()
    if not btih:
        raise core.Cd2Error("task_id_required")
    item = await find_offline_task(client, btih, save_path)
    if item is None:
        return {"ok": True, "status": "not_found"}
    status = _STATUS_MAP.get(int(item.status), "pending")
    out: dict[str, Any] = {"ok": True, "status": status}
    # 任务名就是下到保存目录里的文件/文件夹名：任务被清出离线列表后，靠它去保存目录里确认
    if item.name:
        out["name"] = str(item.name)
    progress = _percent(item)
    if progress is not None:
        out["progress"] = progress
    if status == "failed":
        out["error"] = _ERROR_TEXT
    return out
