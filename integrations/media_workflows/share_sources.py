"""Read only the selected 115 share, using the existing snapshot transport and parser."""

import re
from collections.abc import Callable

from core.exceptions.base import ExternalServiceError
from domain.media_workflows.errors import MediaWorkflowError
from integrations.share115.share115_client import Share115Client
from integrations.share115.share115_errors import Share115Error, classify_share115_error
from integrations.share115.share115_extract import extract_share_files

_HEX_SHA1 = re.compile(r"[0-9a-fA-F]{40}\Z")
_PAGE_SIZE = 200
_LIST_FIELDS = ("list", "filelist", "files", "items")


def _number(value: object) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value):
        value = int(value)
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError
    return value


def _page_cursor(cursor: str | None) -> tuple[int, int | None]:
    if cursor is None:
        return 0, None
    try:
        offset, total = map(_number, cursor.split(":"))
        if not 0 < offset < total:
            raise ValueError
    except ValueError:
        raise MediaWorkflowError("SCAN_INCOMPLETE", "115 分享分页游标缺少有效的总数，请重新分析") from None
    return offset, total


def _snapshot_rows(payload: dict) -> tuple[list[dict], int]:
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise MediaWorkflowError("SCAN_INCOMPLETE", "115 分享快照未返回有效的文件列表")
    lists = [data[name] for name in _LIST_FIELDS if name in data]
    if not lists or any(not isinstance(items, list) or items != lists[0] for items in lists):
        raise MediaWorkflowError("SCAN_INCOMPLETE", "115 分享快照未返回有效的文件列表")
    try:
        total = _number(data.get("count", payload.get("count")))
        if "count" in payload and _number(payload["count"]) != total:
            raise ValueError
    except ValueError:
        raise MediaWorkflowError("SCAN_INCOMPLETE", "115 分享快照未返回一致的文件总数") from None
    return lists[0], total


class ShareSources:
    def __init__(self, factory: Callable[[], Share115Client] = Share115Client, *, account_drive=None) -> None:
        self.factory = factory
        self.account_drive = account_drive

    async def page(self, credential: dict, parent_id: str, cursor: str | None) -> tuple[list[dict], str | None, bool]:
        if credential.get("provider") in {"quark", "uc", "cloud189"}:
            if self.account_drive is None:
                raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "未配置自动转存的分享网盘")
            return await self.account_drive.automation_share_page(credential["binding_id"], credential, parent_id, cursor)
        try:
            directory_id = _number(parent_id)
        except ValueError:
            raise MediaWorkflowError("VALIDATION_ERROR", "115 分享目录身份不合法") from None
        offset, previous_total = _page_cursor(cursor)
        try:
            # Each call uses a new client snapshot cache so execution can recheck live evidence.
            async with self.factory() as client:
                payload = await client.snap(
                    share_code=credential["share_code"],
                    receive_code=credential["receive_code"],
                    cid=directory_id,
                    offset=offset,
                    limit=_PAGE_SIZE,
                )
        except Share115Error as error:
            reason = classify_share115_error(error)
            code = {
                "share115_expired": "SHARE_SOURCE_EXPIRED",
                "share115_bad_code": "SHARE_ACCESS_REJECTED",
                "share115_permission": "SHARE_ACCESS_REQUIRED",
            }.get(reason["reason_code"], "SHARE_SOURCE_UNAVAILABLE")
            raise MediaWorkflowError(code, "115 分享快照当前不可读", retryable=reason["temp_unavailable"]) from None
        except (ExternalServiceError, OSError) as error:
            raise MediaWorkflowError("SHARE_SOURCE_UNAVAILABLE", "115 分享快照当前不可读") from error
        raw, total = _snapshot_rows(payload)
        consumed = offset + len(raw)
        if previous_total not in {None, total} or consumed > total or not raw and consumed < total:
            raise MediaWorkflowError("SCAN_INCOMPLETE", "115 分享快照页数与文件总数不一致")
        normalized = extract_share_files({"list": raw})
        if len(raw) != len(normalized):
            raise MediaWorkflowError("SCAN_INCOMPLETE", "115 分享快照包含无法识别的条目")
        result = []
        for item, parsed in zip(raw, normalized, strict=True):
            parent_field = "pid" if parsed.is_dir else "cid"
            if parent_field in item:
                try:
                    reported_parent = _number(item[parent_field])
                except ValueError:
                    raise MediaWorkflowError("SCAN_INCOMPLETE", "115 分享快照包含无效的父目录身份") from None
                # The virtual share root can contain selections from multiple account directories.
                if (directory_id and reported_parent != directory_id) or parsed.file_id == str(reported_parent):
                    raise MediaWorkflowError("SCAN_INCOMPLETE", "115 分享快照条目与请求目录不一致")
            sha1 = item.get("sha") or item.get("sha1")
            raw_size = item.get("s", item.get("size", item.get("file_size")))
            size = int(raw_size) if raw_size is not None and str(raw_size).isascii() and str(raw_size).isdecimal() else None
            result.append(
                {
                    "id": parsed.file_id,
                    "name": parsed.name,
                    "is_dir": parsed.is_dir,
                    "size": size if not parsed.is_dir else None,
                    "sha1": sha1.lower() if isinstance(sha1, str) and _HEX_SHA1.fullmatch(sha1) else None,
                }
            )
        return result, f"{consumed}:{total}" if consumed < total else None, consumed == total
