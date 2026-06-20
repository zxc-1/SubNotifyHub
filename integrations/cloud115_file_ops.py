from __future__ import annotations

from typing import Any, Dict, List, Union

from core.cloud115_urls import cloud115_web_url, cloud115_webapi_url
from integrations import cloud115_transport
from integrations.cloud115 import client as core


def _cloud115_webapi_url(path: str) -> str:
    return cloud115_webapi_url(path)


def _cloud115_web_url(path: str) -> str:
    return cloud115_web_url(path)


def _ensure_file_ids(file_ids: List[Union[str, int]]) -> None:
    if not file_ids:
        raise core.ValidationError("file_ids 不能为空")
    if any(not str(file_id).strip() for file_id in file_ids):
        raise core.ValidationError("file_ids 不能包含空值")


def _build_file_id_payload(file_ids: List[Union[str, int]]) -> Dict[str, Any]:
    return {f"fid[{idx}]": str(file_id) for idx, file_id in enumerate(file_ids)}


async def get_storage_info(client: Any) -> Dict[str, Any]:
    return await cloud115_transport.sdk_request(
        client,
        url=_cloud115_web_url("/index.php"),
        method="GET",
        params={"ct": "ajax", "ac": "get_storage_info"},
        action="storage_info",
    )


async def get_offline_space(client: Any) -> Dict[str, Any]:
    return await cloud115_transport.sdk_request(
        client,
        url=_cloud115_web_url("/"),
        method="GET",
        params={"ct": "offline", "ac": "space"},
        action="offline_space",
    )


async def get_quota_package_info(client: Any) -> Dict[str, Any]:
    return await cloud115_transport.sdk_request(
        client,
        url=_cloud115_web_url("/web/lixian/"),
        method="GET",
        params={"ct": "lixian", "ac": "get_quota_package_info"},
        action="quota_package",
    )


async def move_files(client: Any, file_ids: List[Union[str, int]], target_cid: int) -> Dict[str, Any]:
    _ensure_file_ids(file_ids)
    data = {"pid": int(target_cid), **_build_file_id_payload(file_ids)}
    resp = await cloud115_transport.sdk_request(
        client,
        url=_cloud115_webapi_url("/files/move"),
        method="POST",
        data=data,
        action="move_files",
    )
    core.logger.ok("移动文件成功：已移动 %d 个文件到目标目录 %d。无需操作。", len(file_ids), target_cid)
    return resp


def _delete_action(to_recycle: bool) -> tuple[str, str]:
    if to_recycle:
        return _cloud115_webapi_url("/rb/delete"), "delete_to_recycle"
    core.logger.warn(
        "永久删除已降级：当前使用“移到回收站”代替永久删除。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：需要彻底删除时，请在 115 回收站手动清空（或实现 rb/clean 流程）。"
    )
    return _cloud115_webapi_url("/rb/delete"), "delete_permanent"


async def delete_files(client: Any, file_ids: List[Union[str, int]], to_recycle: bool = True) -> Dict[str, Any]:
    _ensure_file_ids(file_ids)
    url, action = _delete_action(to_recycle)
    resp = await cloud115_transport.sdk_request(
        client,
        url=url,
        method="POST",
        data=_build_file_id_payload(file_ids),
        action=action,
    )
    core.logger.ok("删除文件成功：已删除 %d 个文件（回收站=%s）。无需操作。", len(file_ids), to_recycle)
    return resp


async def move_file(client: Any, file_id: Union[str, int], target_cid: int) -> bool:
    try:
        await move_files(client, [file_id], target_cid)
        return True
    except Exception as e:
        core.logger.fail(
            "移动文件失败：无法移动文件到目标目录（file_id=%s target_cid=%s err=%s）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议：检查 115 Cookie 是否有效、目标目录是否存在、以及网络/风控状态。",
            file_id,
            int(target_cid or 0),
            str(e)[:300],
        )
        return False


async def delete_file(client: Any, file_id: Union[str, int], to_recycle: bool = True) -> bool:
    try:
        await delete_files(client, [file_id], to_recycle=to_recycle)
        return True
    except Exception as e:
        core.logger.fail(
            "删除文件失败：无法删除文件（file_id=%s to_recycle=%s err=%s）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议：检查 115 Cookie 是否有效、文件是否仍存在、以及网络/风控状态。",
            file_id,
            bool(to_recycle),
            str(e)[:300],
        )
        return False
