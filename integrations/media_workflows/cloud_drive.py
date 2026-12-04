"""Account-scoped owned-file operations for the Quark, UC and Cloud189 drives."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import math
import re
from collections import OrderedDict, deque
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, DirectoryPage
from domain.media_workflows.strm import PlaybackTarget
from services.media_workflows.cloud_pacing import CloudPacer, current_pacing, transfer_wait_seconds
from services.netdisk_rapid.quark_share_client import QuarkShareClient

_QUARK = {
    "quark": ("https://drive.quark.cn/1/clouddrive", "https://pan.quark.cn/account/info"),
    "uc": ("https://pc-api.uc.cn/1/clouddrive", "https://drive.uc.cn/account/info"),
}
_DOWNLOAD_DOMAINS = {"quark": ("quark.cn",), "uc": ("uc.cn",), "cloud189": ("189.cn", "cloud189.cn", "ctyunapi.cn", "ctyunxs.cn")}
_OPAQUE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_DECIMAL = re.compile(r"(?:0|[1-9][0-9]{0,23})")
_SHA1 = re.compile(r"[a-fA-F0-9]{40}")
_MAX_PAGES = 5000
_PAGE_LIMIT = 100


def _unknown() -> MediaWorkflowError:
    return MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "网盘尚未返回可确认的写入结果")


def _incomplete() -> MediaWorkflowError:
    return MediaWorkflowError("SCAN_INCOMPLETE", "网盘目录分页无法确认完整性", retryable=True)


def _nonnegative(value: object) -> int:
    if isinstance(value, str) and len(value) <= 21 and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or not 0 <= value <= 2**63 - 1:
        raise ValueError
    return value


def _safe_name(name: object) -> bool:
    return (
        isinstance(name, str)
        and 0 < len(name.encode()) <= 255
        and name.strip() == name
        and name not in {".", ".."}
        and PurePosixPath(name).name == name
        and not any(character in "\\/" or ord(character) < 32 or ord(character) == 127 for character in name)
    )


class CloudDrive:
    root_id = "0"

    def __init__(self, provider_id: str, binding_id: str, credentials: dict, *, transport: httpx.AsyncBaseTransport | None = None):
        if provider_id not in _DOWNLOAD_DOMAINS:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "该网盘未注册自有媒体目录驱动")
        self.provider_id = provider_id
        self.binding_id = binding_id
        self._cloud189 = provider_id == "cloud189"
        self._credentials = {key: self._credential(credentials.get(key)) for key in ("cookie", "session_key", "session_secret")}
        required = ("session_key", "session_secret") if self._cloud189 else ("cookie",)
        if any(not self._credentials[key] for key in required):
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "网盘账号缺少可验证的会话")
        self._client = httpx.AsyncClient(transport=transport, follow_redirects=False, trust_env=False, timeout=20)
        self.pacer = CloudPacer()
        self._quark = QuarkShareClient(self._client, provider=provider_id, request_scope=self.pacer.request) if not self._cloud189 else None
        self._principal: str | None = None
        self._parents: OrderedDict[str, str] = OrderedDict()
        self._write_lock = asyncio.Lock()

    def configure_pacing(self, config):
        self.pacer.config = config

    @staticmethod
    def _credential(value: object) -> str:
        if value is None:
            return ""
        if not isinstance(value, str) or not value.isascii() or len(value) > 16384 or any(ord(character) < 32 or ord(character) == 127 for character in value):
            raise MediaWorkflowError("VALIDATION_ERROR", "网盘凭据格式无效")
        return value.strip()

    async def close(self) -> None:
        await self._client.aclose()

    def _assert_binding(self, binding_id: str) -> None:
        if binding_id != self.binding_id:
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "网盘账号与文件绑定不一致")

    def _normalize_id(self, value: object) -> str:
        if type(value) is int:
            value = str(value)
        if self._cloud189 and value == "-11":
            value = self.root_id
        if not isinstance(value, str) or not (_DECIMAL if self._cloud189 else _OPAQUE).fullmatch(value):
            raise ValueError
        return value

    def _id(self, value: str, *, allow_root: bool = True) -> str:
        try:
            normalized = self._normalize_id(value)
        except ValueError:
            raise MediaWorkflowError("VALIDATION_ERROR", "网盘目录或文件 ID 无效") from None
        if not allow_root and normalized == self.root_id:
            raise MediaWorkflowError("VALIDATION_ERROR", "不能操作网盘根目录")
        return normalized

    def _provider_id(self, identifier: str) -> str:
        return "-11" if self._cloud189 and identifier == self.root_id else identifier

    async def _send(self, method: str, url: str, headers: dict, write: bool, kwargs: dict) -> httpx.Response:
        try:
            request = httpx.Request(method, url, headers=headers, **kwargs)
            async with self.pacer.request(method, url, kwargs):
                response = await self._client.send(request, follow_redirects=False, auth=None)
        except (httpx.HTTPError, TimeoutError):
            if write:
                raise _unknown() from None
            raise MediaWorkflowError("UPSTREAM_ERROR", "暂时无法读取网盘响应", retryable=True) from None
        return response

    async def _request(self, method: str, url: str, *, headers: dict, write: bool = False, **kwargs) -> dict:
        response = await self._send(method, url, headers, write, kwargs)
        auth_failure = response.status_code in {401, 403}
        if response.status_code == 429:
            if write:
                raise _unknown()
            raise MediaWorkflowError("PROVIDER_RATE_LIMITED", "网盘请求过于频繁", retryable=True)
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            tokens = (payload.get("res_code"), payload.get("code"), payload.get("errorCode"), payload.get("error_code"), payload.get("status"))
            auth_failure |= any(value in (401, 403, "401", "403", "InvalidSessionKey", "InvalidAccessToken", "SessionKeyInvalid") for value in tokens)
            if auth_failure:
                # An account error response may follow a write that the server accepted before rejecting the session.
                if write:
                    raise _unknown()
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "网盘账号授权已失效")
            if not write and (response.status_code == 404 or "FileNotFound" in tokens):
                raise MediaWorkflowError("NOT_FOUND", "网盘目录或文件不存在")
            if response.is_success and self._accepted(payload):
                return payload
        if write:
            raise _unknown()
        if auth_failure:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "网盘账号授权已失效")
        raise MediaWorkflowError("UPSTREAM_ERROR", "网盘响应未确认成功", retryable=True)

    def _accepted(self, payload: dict) -> bool:
        if self._cloud189:
            codes = tuple(payload[key] for key in ("res_code", "errorCode", "error_code") if key in payload)
            # Signed endpoints may omit an error code, but the caller validates the expected response fields.
            return payload.get("success") is not False and all(value in (None, "", 0, "0") for value in codes)
        return (
            payload.get("success") is not False
            and payload.get("code") in (None, 0, "0", "OK")
            and payload.get("status") in (None, 200, "200")
            and (payload.get("success") is True or "code" in payload or "status" in payload)
        )

    def _quark_headers(self) -> dict:
        assert self._quark is not None
        return {"Cookie": self._credentials["cookie"], "User-Agent": self._quark.user_agent, "Referer": self._quark.referer}

    async def _quark_request(self, method, path, *, params=None, data=None, write=False, download=False):
        assert self._quark is not None
        origin = self._quark.origin if download else _QUARK[self.provider_id][0]
        options = {"json": data} if data is not None else {}
        if "json" in options:
            options["content"] = json.dumps(options.pop("json")).encode()
        headers = self._quark_headers()
        if data is not None:
            headers["Content-Type"] = "application/json"
        return await self._request(
            method, origin + path, headers=headers, params={"pr": self._quark.product, "fr": "pc", **(params or {})}, write=write, **options
        )

    async def _signed(self, method, path, *, params=None, data=None, write=False):
        date = format_datetime(datetime.now(UTC), usegmt=True)
        key = self._credentials["session_key"]
        material = f"SessionKey={key}&Operate={method}&RequestURI={path}&Date={date}"
        signature = hmac.new(self._credentials["session_secret"].encode(), material.encode(), hashlib.sha1).hexdigest().upper()
        headers = {
            "Date": date,
            "SessionKey": key,
            "Signature": signature,
            "X-Request-ID": str(uuid4()),
            "Accept": "application/json;charset=UTF-8",
            "User-Agent": "SubNotifyHub/2",
        }
        defaults = {"clientType": "TELEPC", "version": "7.2.4.0", "channelId": "web_cloud.189.cn"}
        return await self._request(method, "https://api.cloud.189.cn" + path, headers=headers, params={**defaults, **(params or {})}, data=data, write=write)

    async def _cloud189_rename(self, identifier: str, name: str) -> None:
        # The web rename endpoint uses the open web signature and the same session key as the signed account endpoints.
        data = {"fileId": identifier, "destFileName": name}
        timestamp = str(int(datetime.now(UTC).timestamp() * 1000))
        app_key = "600100422"
        values = {**data, "AppKey": app_key, "Timestamp": timestamp}
        material = "&".join(f"{key}={value}" for key, value in sorted(values.items()))
        headers = {
            "Sign-Type": "1",
            "Signature": hashlib.md5(material.encode(), usedforsecurity=False).hexdigest(),
            "Timestamp": timestamp,
            "AppKey": app_key,
            "Accept": "application/json;charset=UTF-8",
        }
        if cookie := self._credentials["cookie"]:
            headers["Cookie"] = cookie
        await self._request(
            "POST",
            "https://cloud.189.cn/api/open/file/renameFile.action",
            headers=headers,
            params={"sessionKey": self._credentials["session_key"]},
            data=data,
            write=True,
        )

    async def _account(self) -> dict:
        if self._cloud189:
            return await self._signed("GET", "/getUserInfo.action")
        result = await self._request("GET", _QUARK[self.provider_id][1], headers=self._quark_headers(), params={"fr": "pc", "platform": "pc"})
        account = result.get("data")
        return account if isinstance(account, dict) else {}

    async def probe(self) -> str:
        account = await self._account()
        if self._cloud189:
            principal = account.get("userId")
            if principal in (None, "", "0", 0):
                user_md5 = account.get("uMd5")
                principal = user_md5.upper() if isinstance(user_md5, str) and re.fullmatch(r"[a-fA-F0-9]{32}", user_md5) else None
        else:
            principal = account.get("user_id") or account.get("uid") or account.get("account")
        if type(principal) is int:
            principal = str(principal)
        if not isinstance(principal, str) or len(principal) > 256 or not principal.strip() or principal.strip() == "0":
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "网盘未返回稳定账号身份")
        digest = hashlib.sha256(f"{self.provider_id}:user:{principal.strip()}".encode()).hexdigest()
        if self._principal is not None and not hmac.compare_digest(self._principal, digest):
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "网盘账号与原绑定身份不同")
        self._principal = digest
        return digest

    async def verify_binding(self, binding_id: str) -> str:
        self._assert_binding(binding_id)
        return await self.probe()

    async def _ready(self, binding_id: str) -> None:
        self._assert_binding(binding_id)
        if self._principal is None:
            await self.probe()

    def _entry(self, raw: object, parent: str, is_dir: bool | None = None) -> CloudEntry:
        if not isinstance(raw, dict):
            raise ValueError
        if self._cloud189:
            identifier, name = self._normalize_id(raw["id"]), raw["name"]
            remote_parent = raw.get("parentId", raw.get("parentFolderId"))
        else:
            identifier, name = self._normalize_id(raw["fid"]), raw["file_name"]
            remote_parent = raw.get("pdir_fid")
            is_dir = raw["dir"]
        if remote_parent is not None and self._normalize_id(remote_parent) != parent:
            raise ValueError
        if identifier in {self.root_id, parent} or type(is_dir) is not bool or not _safe_name(name):
            raise ValueError
        size = _nonnegative(raw.get("size", 0)) if is_dir else _nonnegative(raw["size"])
        sha1 = raw.get("sha1")
        sha1 = sha1.lower() if isinstance(sha1, str) and _SHA1.fullmatch(sha1) and not is_dir else None
        timestamp = raw.get("updated_at") if not self._cloud189 else None
        milliseconds = timestamp if type(timestamp) is int and 0 <= timestamp <= 2**63 - 1 else None
        self._parents[identifier] = parent
        self._parents.move_to_end(identifier)
        if len(self._parents) > 4096:
            self._parents.popitem(last=False)
        return CloudEntry(self.binding_id, identifier, parent, name, is_dir, size, sha1, None, milliseconds)

    def _read_cursor(self, cursor: str | None, parent: str, limit: int) -> tuple[int, int, int | None, str | None, bool]:
        if cursor is None:
            return 1, 0, None, None, False
        try:
            if len(cursor) > 1024:
                raise ValueError
            provider, binding, directory, size, page, count, total, fingerprint, short = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
            if (
                [provider, binding, directory, size] != [self.provider_id, self.binding_id, parent, limit]
                or type(page) is not int
                or not 2 <= page <= _MAX_PAGES
                or type(count) is not int
                or not 1 <= count <= limit * (page - 1)
                or total is not None
                and (type(total) is not int or total < count)
                or not isinstance(fingerprint, str)
                or type(short) is not bool
            ):
                raise ValueError
        except (ValueError, TypeError):
            raise MediaWorkflowError("VALIDATION_ERROR", "分页游标与网盘目录不匹配") from None
        return page, count, total, fingerprint, short

    async def _page(self, parent: str, cursor: str | None, limit: int) -> DirectoryPage:
        page, count, total, previous_fingerprint, short = self._read_cursor(cursor, parent, limit)
        if self._cloud189:
            payload = await self._signed(
                "GET",
                "/listFiles.action",
                params={
                    "folderId": self._provider_id(parent),
                    "fileType": "0",
                    "mediaAttr": "0",
                    "iconOption": "5",
                    "pageNum": str(page),
                    "pageSize": str(limit),
                    "recursive": "0",
                    "orderBy": "filename",
                    "descending": "false",
                },
            )
        else:
            payload = await self._quark_request("GET", "/file/sort", params={"pdir_fid": parent, "_size": limit, "_fetch_total": 1, "_page": page})
        try:
            if self._cloud189:
                listing = payload["fileListAO"]
                files, folders = listing.get("fileList", []), listing.get("folderList", [])
                if not {"fileList", "folderList"}.intersection(listing) or not isinstance(files, list) or not isinstance(folders, list):
                    raise ValueError
                entries = tuple(self._entry(row, parent, is_dir) for rows, is_dir in ((files, False), (folders, True)) for row in rows)
            else:
                listing = payload["data"]["list"]
                metadata = payload.get("metadata", {})
                if not isinstance(listing, list) or not isinstance(metadata, dict):
                    raise ValueError
                if "_total" in metadata:
                    reported = _nonnegative(metadata["_total"])
                    if total is not None and reported != total:
                        raise ValueError
                    total = reported
                entries = tuple(self._entry(row, parent) for row in listing)
        except (KeyError, TypeError, ValueError, AttributeError):
            raise _incomplete() from None
        identifiers = sorted(row.file_id for row in entries)
        fingerprint = hashlib.sha256(json.dumps(identifiers).encode()).hexdigest()
        received = count + len(entries)
        if (
            len(entries) > limit
            or len(set(identifiers)) != len(entries)
            or entries
            and previous_fingerprint == fingerprint
            or not self._cloud189
            and entries
            and short
            or total is not None
            and (received > total or len(entries) < limit and received != total)
        ):
            raise _incomplete()
        complete = not entries or total == received
        if complete:
            return DirectoryPage(entries, None, True)
        if page == _MAX_PAGES:
            raise _incomplete()
        next_state = [self.provider_id, self.binding_id, parent, limit, page + 1, received, total, fingerprint, len(entries) < limit]
        encoded = base64.urlsafe_b64encode(json.dumps(next_state, separators=(",", ":")).encode()).decode().rstrip("=")
        return DirectoryPage(entries, encoded, False)

    async def list_page(self, binding_id: str, parent_id: str, cursor: str | None, page_size: int) -> DirectoryPage:
        parent = self._id(parent_id)
        if type(page_size) is not int or page_size < 1:
            raise MediaWorkflowError("VALIDATION_ERROR", "网盘目录分页大小无效")
        await self._ready(binding_id)
        return await self._page(parent, cursor, min(page_size, _PAGE_LIMIT))

    async def _children(self, parent_id: str) -> AsyncIterator[CloudEntry]:
        cursor = None
        seen = set()
        while True:
            page = await self._page(parent_id, cursor, _PAGE_LIMIT)
            for entry in page.entries:
                if entry.file_id in seen:
                    raise _incomplete()
                seen.add(entry.file_id)
                yield entry
            if page.complete:
                return
            cursor = page.next_cursor

    async def _stat(self, identifier: str) -> CloudEntry:
        if identifier == self.root_id:
            return CloudEntry(self.binding_id, self.root_id, self.root_id, "", True, 0, None, None, None)
        hint = self._parents.get(identifier)
        queue = deque((hint, self.root_id)) if hint and hint != self.root_id else deque((self.root_id,))
        visited = set()
        entries_read = 0
        while queue:
            parent = queue.popleft()
            if parent in visited:
                continue
            visited.add(parent)
            try:
                async for entry in self._children(parent):
                    if entry.file_id == identifier:
                        return entry
                    if entry.is_dir:
                        queue.append(entry.file_id)
                    entries_read += 1
                    if entries_read >= 50000:
                        raise _incomplete()
            except MediaWorkflowError as exc:
                if exc.code != "NOT_FOUND" or parent == self.root_id:
                    raise
        raise MediaWorkflowError("NOT_FOUND", "网盘目录或文件不存在")

    async def stat(self, binding_id: str, file_id: str) -> CloudEntry:
        identifier = self._id(file_id)
        await self._ready(binding_id)
        return await self._stat(identifier)

    async def free_space_bytes(self, binding_id: str) -> int:
        self._assert_binding(binding_id)
        await self.verify_binding(binding_id)
        info = await self._account() if self._cloud189 else await self._quark_request("GET", "/member")
        try:
            if self._cloud189:
                capacity = info["cloudCapacityInfo"]
                total, used = _nonnegative(capacity["totalSize"]), _nonnegative(capacity["usedSize"])
            else:
                capacity = info["data"]
                total_key, used_key = ("total_capacity", "use_capacity") if "total_capacity" in capacity else ("secret_total_capacity", "secret_use_capacity")
                total, used = _nonnegative(capacity[total_key]), _nonnegative(capacity[used_key])
            if not total or used > total:
                raise ValueError
        except (TypeError, KeyError, ValueError):
            raise MediaWorkflowError("TARGET_SPACE_UNKNOWN", "网盘未返回可确认的可用字节数") from None
        return total - used

    async def _verify_written(self, file_id: str, parent_id: str, name: str, is_dir: bool) -> CloudEntry:
        try:
            async for entry in self._children(parent_id):
                if (entry.file_id, entry.name, entry.is_dir) == (file_id, name, is_dir):
                    return entry
        except MediaWorkflowError:
            raise _unknown() from None
        raise _unknown()

    async def mkdir(self, binding_id: str, parent_id: str, name: str, operation_key: str) -> CloudEntry:
        parent = self._id(parent_id)
        if not _safe_name(name):
            raise MediaWorkflowError("VALIDATION_ERROR", "网盘目录名称无效")
        async with self._write_lock:
            await self.verify_binding(binding_id)
            if self._cloud189:
                response = await self._signed(
                    "POST",
                    "/createFolder.action",
                    params={"folderName": name, "relativePath": "", "parentFolderId": self._provider_id(parent)},
                    write=True,
                )
                new_id = response.get("id")
            else:
                response = await self._quark_request(
                    "POST",
                    "/file",
                    data={"dir_init_lock": False, "dir_path": "", "file_name": name, "pdir_fid": parent},
                    write=True,
                )
                data = response.get("data")
                new_id = data.get("fid") if isinstance(data, dict) else None
            try:
                identifier = self._normalize_id(new_id)
                if identifier in {self.root_id, parent}:
                    raise ValueError
            except ValueError:
                raise _unknown() from None
            return await self._verify_written(identifier, parent, name, True)

    async def rename(self, binding_id: str, file_id: str, name: str, operation_key: str) -> CloudEntry:
        identifier = self._id(file_id, allow_root=False)
        if not _safe_name(name):
            raise MediaWorkflowError("VALIDATION_ERROR", "网盘文件名称无效")
        async with self._write_lock:
            await self.verify_binding(binding_id)
            source = await self._stat(identifier)
            if self._cloud189:
                await self._cloud189_rename(identifier, name)
            else:
                await self._quark_request("POST", "/file/rename", data={"fid": identifier, "file_name": name}, write=True)
            return await self._verify_written(identifier, source.parent_id, name, source.is_dir)

    async def _batch(self, operation: str, source: CloudEntry, target: str | None) -> None:
        if self._cloud189:
            items = [{"fileId": source.file_id, "fileName": source.name, "isFolder": int(source.is_dir)}]
            params = {"type": operation.upper(), "taskInfos": json.dumps(items, ensure_ascii=False, separators=(",", ":"))}
            if target is not None:
                params["targetFolderId"] = self._provider_id(target)
            result = await self._signed("POST", "/batch/createBatchTask.action", data=params, write=True)
            task = result.get("taskId")
            if not isinstance(task, (str, int)) or not task:
                raise _unknown()
            await self._poll_cloud189(operation.upper(), str(task))
            return
        data = {"action_type": 2 if operation == "delete" else 1, "exclude_fids": [], "filelist": [source.file_id]}
        if target is not None:
            data["to_pdir_fid"] = target
        await self._quark_request("POST", f"/file/{operation}", data=data, write=True)

    async def _poll_cloud189(self, operation: str, task_id: str) -> None:
        config = current_pacing(self.pacer.config)
        budget = transfer_wait_seconds(config, self.provider_id, 1, batch=operation != "SHARE_SAVE")
        interval = max(0.25, config.task_status_check_seconds * config.delay_multiplier)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + budget if budget > 0 else None
        waited = 0.0
        for attempt in range(math.ceil(budget / interval) + 1):
            if attempt:
                assert deadline is not None
                remaining = min(budget - waited, deadline - loop.time())
                if remaining <= 0:
                    break
                delay = min(interval, remaining)
                await asyncio.sleep(delay)
                waited += delay
            try:
                # A zero wait budget permits one normal status request without a polling delay.
                async with asyncio.timeout_at(deadline):
                    row = await self._signed("POST", "/batch/checkBatchTask.action", data={"type": operation, "taskId": task_id})
            except (MediaWorkflowError, TimeoutError):
                raise _unknown() from None
            status = row.get("taskStatus")
            if status in (2, "2"):
                raise MediaWorkflowError("PATH_CONFLICT", "天翼云盘提交的任务存在目标冲突")
            if status in (4, "4") and all(row.get(key) in (None, 0, "0") for key in ("failedCount", "skipCount")):
                return
            if status not in (1, "1", 3, "3"):
                raise _unknown()
        raise _unknown()

    async def move(self, binding_id: str, file_id: str, parent_id: str, operation_key: str) -> CloudEntry:
        identifier, parent = self._id(file_id, allow_root=False), self._id(parent_id)
        if identifier == parent:
            raise MediaWorkflowError("VALIDATION_ERROR", "不能把网盘目录移动到自身")
        async with self._write_lock:
            await self.verify_binding(binding_id)
            source = await self._stat(identifier)
            await self._batch("move", source, parent)
            return await self._verify_written(identifier, parent, source.name, source.is_dir)

    async def copy(self, binding_id: str, file_id: str, parent_id: str, operation_key: str) -> None:
        identifier, parent = self._id(file_id, allow_root=False), self._id(parent_id)
        if identifier == parent:
            raise MediaWorkflowError("VALIDATION_ERROR", "不能把网盘目录复制到自身")
        async with self._write_lock:
            await self.verify_binding(binding_id)
            source = await self._stat(identifier)
            await self._batch("copy", source, parent)

    async def delete(self, binding_id: str, file_id: str, operation_key: str) -> None:
        identifier = self._id(file_id, allow_root=False)
        async with self._write_lock:
            await self.verify_binding(binding_id)
            source = await self._stat(identifier)
            if source.is_dir:
                async for _ in self._children(identifier):
                    raise MediaWorkflowError("VALIDATION_ERROR", "请先逐项删除已经确认的目录内容")
            await self._batch("delete", source, None)
            try:
                async for entry in self._children(source.parent_id):
                    if entry.file_id == identifier:
                        raise _unknown()
            except MediaWorkflowError:
                raise _unknown() from None

    async def remove_empty_dir(self, binding_id: str, file_id: str, operation_key: str) -> None:
        self._assert_binding(binding_id)
        raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "当前网盘驱动缺少托管暂存目录归属证明")

    def _download_url(self, value: object) -> str:
        try:
            parsed = urlsplit(value if isinstance(value, str) else "")
            hostname = (parsed.hostname or "").lower()
            if (
                isinstance(value, str)
                and parsed.scheme == "https"
                and parsed.username is None
                and parsed.password is None
                and parsed.port in (None, 443)
                and any(hostname == suffix or hostname.endswith("." + suffix) for suffix in _DOWNLOAD_DOMAINS[self.provider_id])
            ):
                return value
        except ValueError:
            pass
        raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "网盘返回的播放地址无法验证")

    async def resolve_playback(self, binding_id: str, file_id: str, user_agent: str) -> PlaybackTarget:
        file = await self.stat(binding_id, self._id(file_id, allow_root=False))
        if file.is_dir:
            raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "网盘目录没有可播放文件")
        if self._cloud189:
            info = await self._signed("GET", "/getFileDownloadUrl.action", params={"fileId": file.file_id, "dt": "3", "flag": "1"})
            url = self._download_url(info.get("fileDownloadUrl"))
            return PlaybackTarget(url, {"User-Agent": "SubNotifyHub/2"}, None, False, False, self.provider_id)
        info = await self._quark_request("POST", "/file/download", params={"entry": "ft"}, data={"fids": [file.file_id]}, download=True)
        data = info.get("data")
        if isinstance(data, dict):
            rows = data.get("list", data.get("items", [data]))
        else:
            rows = data
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "网盘下载响应未明确匹配唯一文件")
        row = rows[0]
        if row.get("fid", file.file_id) != file.file_id:
            raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "网盘下载响应中的文件与请求不一致")
        url = self._download_url(row.get("download_url") or row.get("url") or row.get("downloadUrl"))
        return PlaybackTarget(url, self._quark_headers(), None, True, True, self.provider_id)

    async def cloud189_share_manifest(self, binding_id, share):
        from integrations.media_workflows.cloud189_share_playback import Cloud189Share

        self._assert_binding(binding_id)
        return await Cloud189Share(self).manifest(share)

    async def resolve_cloud189_share(self, binding_id, share, leaf, user_agent):
        from integrations.media_workflows.cloud189_share_playback import Cloud189Share

        self._assert_binding(binding_id)
        return await Cloud189Share(self).resolve(share, leaf, user_agent)
