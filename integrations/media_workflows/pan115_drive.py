"""Translate authenticated p115client calls into account-scoped media drive facts."""

from __future__ import annotations

import asyncio
import base64
import errno
import inspect
import json
import re
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import replace
from functools import partial
from http.cookies import CookieError
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

import httpx

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, DirectoryPage
from domain.media_workflows.strm import PlaybackTarget
from integrations.media_workflows.credentials import (
    CREDENTIAL_SOURCE,
    assert_same_principal,
    credential_ref,
    principal_digest,
    read_cloud115_cookie,
)
from services.media_workflows.config import Pan115Config

if TYPE_CHECKING:
    from services.media_workflows.stores.library import BindingRecord, LibraryStore

_RATE_CODES = {"429", "911", "590075", "990005", "990009", "990019"}
_AUTH_CODES = {"99", "401", "990001", "40101004", "40101017", "40101032"}
_MISSING_CODES = {"10014", "20009", "20018", "31001", "31003", "50003", "50015", "800001", "90008", "430004"}
_PACING_FIELDS = {
    "fs_files": "path_lookup_seconds",
    "fs_file": "path_lookup_seconds",
    "fs_rename_app": "rename_seconds",
    "fs_move": "file_operation_seconds",
    "fs_copy": "file_operation_seconds",
    "fs_delete": "delete_seconds",
    "share_receive": "share_save_seconds",
    "fs_mkdir": "folder_create_seconds",
    "clouddownload_task_list": "task_status_check_seconds",
}
_BAD_SHARE_CODE = re.compile(
    r"(?:(?:您输入的)?(?:(?:分享)?(?:访问码|提取码|接收码|访问密码)|分享密码)(?:错误|不正确|有误|无效)(?:[，,。]\s*请重新输入)?"
    r"|(?:invalid|incorrect|wrong) (?:receive[_ ]code|access code|extraction code)"
    r"|(?:receive[_ ]code|access code|extraction code) (?:is )?(?:invalid|incorrect|wrong))[。.!！]?",
    re.IGNORECASE,
)


class _SdkClient:
    def __init__(self, cookie: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        from p115client import P115Client

        self.sdk = P115Client(cookie, console_qrcode=False)
        self.http = httpx.AsyncClient(timeout=15.0, follow_redirects=False, trust_env=False, transport=transport)

    async def close(self) -> None:
        await self.http.aclose()
        self.sdk.cookies.clear()

    async def _request(self, *, url: str, method: str, async_: bool, parse: Callable, cookies=None, **kwargs):
        request = self.http.build_request(method, url, cookies=cookies, **kwargs)
        response = await self.http.send(request)
        response.raise_for_status()
        return parse(response, response.content)

    def __getattr__(self, method: str):
        return partial(getattr(self.sdk, method), request=self._request)


def _provider_error(code: str, *, write: bool = False) -> MediaWorkflowError:
    if code in _RATE_CODES and not (write and code in {"990009", "990019"}):
        return MediaWorkflowError("PROVIDER_RATE_LIMITED", "115 暂时限制了请求频率", retryable=not write)
    if code in _AUTH_CODES or code == "403":
        return MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "115 账号凭据不可用")
    if code in _MISSING_CODES:
        return MediaWorkflowError("NOT_FOUND", "115 文件或目录不存在")
    if code == "20004":
        return MediaWorkflowError("PLAN_STALE", "115 目标目录存在同名项目")
    if code == "91005":
        return MediaWorkflowError("TARGET_SPACE_LOW", "115 目标可用空间不足")
    if write:
        return MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "115 写入结果需要重新核验")
    return MediaWorkflowError("UPSTREAM_ERROR", "115 返回了无法确认的响应", retryable=True)


def _response_code(data: Mapping) -> str:
    return str(next((data[k] for k in ("errno", "errNo", "errcode", "errCode", "code", "msg_code") if data.get(k)), ""))


def _mapping_response(value: Any, *, write: bool = False) -> Mapping:
    if isinstance(value, Mapping):
        if value.get("state") in (True, 1, "1") and _response_code(value) in {"", "0"}:
            return value
        raise _provider_error(_response_code(value), write=write)
    raise _provider_error("", write=write)


def _nonnegative(value: Any) -> int:
    if type(value) is int and 0 <= value < 2**63:
        return value
    if isinstance(value, str) and 0 < len(value) <= 19 and value.isascii() and value.isdecimal():
        return _nonnegative(int(value))
    raise ValueError("invalid integer field")


def _identifier(value: Any) -> str:
    return str(_nonnegative(value))


def _input_id(value: str, *, root: bool = True) -> str:
    try:
        if not isinstance(value, str) or _identifier(value) != value or (not root and value == "0"):
            raise ValueError
    except ValueError:
        raise MediaWorkflowError("VALIDATION_ERROR", "115 文件或目录 ID 不合法") from None
    return value


def _write_name(name: str) -> None:
    if not isinstance(name, str) or not name.strip() or name in {".", ".."} or any(char in name for char in '/\\\x00"<>'):
        raise MediaWorkflowError("VALIDATION_ERROR", "115 目标名称不合法")


def _field(row: Mapping, *keys: str, default=None):
    return next((row[k] for k in keys if row.get(k) not in (None, "")), default)


def _check_share_receive_response(value: Any) -> None:
    if isinstance(value, Mapping) and value.get("state") in (False, 0, "0"):
        message = _field(value, "error", "message", "msg", "error_msg", "info", "tip")
        if isinstance(message, str) and _BAD_SHARE_CODE.fullmatch(message.strip()):
            # Pending-write and other known provider codes take precedence over the message.
            code = _response_code(value)
            error = _provider_error(code, write=True)
            if code not in _RATE_CODES and error.code == "OPERATION_OUTCOME_UNKNOWN":
                raise MediaWorkflowError("SHARE_ACCESS_REJECTED", "115 已拒绝该分享的访问码")
            raise error
    _mapping_response(value, write=True)


def _cloud_entry(binding_id: str, row: Mapping) -> CloudEntry:
    if not isinstance(row, Mapping):
        raise ValueError("missing file metadata")
    if _nonnegative(_field(row, "aid", "area_id", default=1)) != 1:
        raise MediaWorkflowError("NOT_FOUND", "115 文件不在绑定账号的网盘目录内")
    if "n" in row:
        is_dir = "fid" not in row
        file_id = _identifier(row["cid" if is_dir else "fid"])
        parent_id = _identifier(row["pid" if is_dir else "cid"])
    else:
        category = _field(row, "file_category")
        is_dir = "file_id" not in row if category is None else _nonnegative(category) == 0
        file_id = _identifier(_field(row, "file_id", "category_id"))
        parent_id = _identifier(row.get("parent_id") if is_dir else _field(row, "parent_id", "category_id"))
    name = _field(row, "n", "file_name", "category_name")
    if not isinstance(name, str) or not name:
        raise ValueError("missing filename")
    modified = _field(row, "te", "user_utime", "user_ptime", "time_edit")
    pickcode = _field(row, "pc", "pick_code", "pickcode")
    sha1 = _field(row, "sha", "sha1", "file_sha1")
    if any(value is not None and not isinstance(value, str) for value in (pickcode, sha1)):
        raise ValueError("invalid file metadata")
    size = 0 if is_dir else _nonnegative(_field(row, "s", "file_size", "size"))
    return CloudEntry(
        binding_id,
        file_id,
        parent_id,
        name,
        is_dir,
        size,
        sha1.lower() if sha1 else None,
        pickcode,
        _nonnegative(modified) * 1000 if modified is not None else None,
    )


def _encode_cursor(binding_id: str, parent_id: str, offset: int, count: int, version: str | None) -> str:
    data = json.dumps((binding_id, parent_id, offset, count, version), separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _decode_cursor(binding_id: str, parent_id: str, cursor: str | None) -> tuple[int, int | None, str | None]:
    if cursor is None:
        return 0, None, None
    try:
        if len(cursor) > 256:
            raise ValueError
        scope_binding, scope_parent, offset, count, version = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if (scope_binding, scope_parent) != (binding_id, parent_id) or version is not None and not isinstance(version, str):
            raise ValueError
        if not 0 < _nonnegative(offset) < _nonnegative(count):
            raise ValueError
        return offset, count, version
    except (ValueError, TypeError):
        raise MediaWorkflowError("VALIDATION_ERROR", "115 目录分页游标无效") from None


class Pan115Drive:
    def __init__(
        self,
        store: LibraryStore,
        *,
        cookie_reader: Callable[[], str] = read_cloud115_cookie,
        client_factory: Callable[[str], Any] | None = None,
        min_interval_seconds: float = 0.2,
        credential_source: str = CREDENTIAL_SOURCE,
    ) -> None:
        self._store = store
        self._read_cookie = cookie_reader
        self._credential_source = credential_source
        self._client_factory = client_factory
        self._min_interval = min_interval_seconds
        self._pacing = Pan115Config()
        self._next_call_at = 0.0
        self._backoff_until = 0.0
        self._lock = asyncio.Lock()
        self._cache: tuple[BindingRecord, Any] | None = None
        self._playback_urls: OrderedDict[tuple, tuple[int, PlaybackTarget]] = OrderedDict()

    def configure_pacing(self, pacing: Pan115Config) -> None:
        self._pacing = pacing

    async def _cookie(self) -> str:
        value = self._read_cookie()
        if inspect.isawaitable(value):
            value = await value
        return value.strip()

    async def _wait_for_spacing(self, loop: asyncio.AbstractEventLoop) -> None:
        while True:
            remaining = self._next_call_at - loop.time()
            if remaining <= 0:
                return
            await asyncio.sleep(remaining)

    async def close(self) -> None:
        async with self._lock:
            await self._clear_client()

    @staticmethod
    async def _close_client(client: Any) -> None:
        if close := getattr(client, "close", None):
            await close()

    async def _clear_client(self) -> None:
        cached, self._cache = self._cache, None
        self._playback_urls.clear()
        if cached is not None:
            await self._close_client(cached[1])

    async def _invoke(self, client: Any, method: str, *args, write: bool = False, **kwargs) -> Any:
        from services.media_workflows.cloud_pacing import current_pacing

        loop = asyncio.get_running_loop()
        if loop.time() < self._backoff_until:
            error = _provider_error("429", write=write)
            error.details = {"retry_at_ms": self._store.jobs.clock() + int((self._backoff_until - loop.time()) * 1000) + 1}
            raise error
        await self._wait_for_spacing(loop)
        if self._cache is not None and self._cache[1] is client:
            reference = credential_ref(await self._cookie(), source=self._credential_source)
            if reference != self._cache[0].credential_ref:
                await self._clear_client()
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "115 凭据版本在请求前已变化", retryable=True)
        started_at = loop.time()
        pacing = current_pacing(self._pacing)
        field = _PACING_FIELDS.get(method)
        interval = (getattr(pacing, field) if field else 0) * pacing.delay_multiplier
        try:
            return await getattr(client, method)(*args, async_=True, **kwargs)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                try:
                    delay = max(1, int(exc.response.headers.get("Retry-After", "10")))
                except ValueError:
                    delay = 10
                self._backoff_until = max(self._backoff_until, loop.time() + delay)
                error = _provider_error("429", write=write)
                error.details = {"retry_at_ms": self._store.jobs.clock() + delay * 1000}
                raise error from None
            raise _provider_error(str(exc.response.status_code), write=write) from None
        except OSError as exc:
            if isinstance(exc.args[-1] if exc.args else None, Mapping):
                raise _provider_error(_response_code(exc.args[-1]), write=write) from None
            auth_errno = getattr(errno, "EAUTH", None)
            if auth_errno is not None and exc.errno == auth_errno:
                raise _provider_error("401", write=write) from None
            raise _provider_error("", write=write) from None
        except (httpx.HTTPError, ValueError, TypeError, KeyError, LookupError, AttributeError):
            raise _provider_error("", write=write) from None
        finally:
            deadline = started_at + self._min_interval * pacing.delay_multiplier
            if interval:
                operation_start = started_at if method in {"fs_files", "fs_file"} else loop.time()
                deadline = max(deadline, operation_start + interval)
            self._next_call_at = deadline

    async def _request(self, client: Any, method: str, *args, write: bool = False, **kwargs) -> Mapping:
        try:
            response = await self._invoke(client, method, *args, write=write, **kwargs)
            return _mapping_response(response, write=write)
        except MediaWorkflowError as exc:
            await self._note_provider_failure(client, exc)
            raise

    async def _note_provider_failure(self, client: Any, exc: MediaWorkflowError) -> None:
        if exc.code == "PROVIDER_RATE_LIMITED":
            now = asyncio.get_running_loop().time()
            if self._backoff_until <= now:
                self._backoff_until = now + 10
        if exc.code == "CREDENTIAL_UNAVAILABLE" and not exc.retryable and self._cache is not None and self._cache[1] is client:
            await self._store.flag_binding(self._cache[0], "unavailable")
            await self._clear_client()

    def _new_client(self, cookie: str) -> Any:
        try:
            # Resolve the SDK per login so every 115 account shares the same client implementation.
            return (self._client_factory or _SdkClient)(cookie)
        except (ImportError, ValueError, TypeError, CookieError):
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "115 SDK 或账号凭据不可用") from None

    async def _confirm_identity(self, client: Any, record: BindingRecord | None, cookie: str, reference: str) -> BindingRecord:
        """Read the signed-in 115 account and confirm it is the bound principal."""
        result = await self._request(client, "user_my_info")
        info = result.get("data", result)
        account_ids = {_identifier(info[key]) for key in ("uid", "user_id") if isinstance(info, Mapping) and key in info}
        if len(account_ids) != 1:
            raise ValueError("missing or conflicting 115 account identity")
        user_id = account_ids.pop()
        if user_id == "0" or await self._cookie() != cookie:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "115 登录状态或凭据版本已变化", retryable=True)
        digest = principal_digest(user_id)
        if record is not None:
            try:
                assert_same_principal(record.principal_digest, digest)
            except MediaWorkflowError:
                await self._store.flag_binding(record, "identity_changed")
                raise
        return await self._store.confirm_binding(record, digest, reference)

    async def _authenticate(self, record: BindingRecord | None, *, force: bool = False) -> tuple[BindingRecord, Any]:
        cookie = await self._cookie()
        reference = credential_ref(cookie, source=self._credential_source) if cookie else None
        retained_playback = {}
        if self._cache is not None:
            saved, client = self._cache
            if record == saved and record.state == "verified" and reference == saved.credential_ref:
                if not force:
                    return saved, client
                retained_playback = self._playback_urls.copy()
            await self._clear_client()
        if reference is None:
            if record is not None:
                await self._store.flag_binding(record, "unavailable")
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "请配置或更新 115 账号 Cookie")

        client = self._new_client(cookie)
        try:
            saved = await self._confirm_identity(client, record, cookie, reference)
        except ValueError:
            await self._close_client(client)
            if record is not None:
                await self._store.flag_binding(record, "unavailable")
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "115 登录响应缺少可确认的账号身份") from None
        except BaseException as exc:
            await self._close_client(client)
            if record and isinstance(exc, MediaWorkflowError) and exc.code == "CREDENTIAL_UNAVAILABLE" and not exc.retryable:
                await self._store.flag_binding(record, "unavailable")
            raise
        self._cache = (saved, client)
        if saved == record:
            # Only restore active URLs after the forced account check confirms the same identity and credential revision.
            self._playback_urls.update(retained_playback)
        return saved, client

    async def _bound(self, binding_id: str, *, force: bool = False) -> tuple[BindingRecord, Any]:
        record = await self._store.binding(binding_id)
        if record.state == "retired" or not record.credential_ref.startswith(self._credential_source + ":"):
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "115 绑定的凭据来源不可用")
        return await self._authenticate(record, force=force)

    async def verify_default_binding(self) -> BindingRecord:
        async with self._lock:
            saved, _ = await self._authenticate(await self._store.default_binding(), force=True)
            return saved

    async def verify_binding(self, binding_id: str) -> str:
        async with self._lock:
            record, _ = await self._bound(binding_id)
            return record.principal_digest

    async def list_page(self, binding_id: str, parent_id: str, cursor: str | None, page_size: int) -> DirectoryPage:
        async with self._lock:
            _, client = await self._bound(binding_id)
            return await self._page(client, binding_id, parent_id, cursor, page_size)

    async def _page(self, client: Any, binding_id: str, parent_id: str, cursor: str | None, page_size: int) -> DirectoryPage:
        _input_id(parent_id)
        if type(page_size) is not int or not 1 <= page_size <= 1150:
            raise MediaWorkflowError("VALIDATION_ERROR", "115 目录分页大小应为 1 至 1150")
        offset, previous_count, previous_version = _decode_cursor(binding_id, parent_id, cursor)
        response = await self._request(
            client,
            "fs_files",
            {
                "cid": parent_id,
                "aid": 1,
                "offset": offset,
                "limit": page_size,
                "cur": 1,
                "show_dir": 1,
                "record_open_time": 0,
                "o": "file_name",
                "asc": 1,
                "fc_mix": 1,
            },
        )
        try:
            return self._parse_page(response, binding_id, parent_id, offset, previous_count, previous_version, page_size)
        except (KeyError, TypeError, ValueError):
            raise MediaWorkflowError("SCAN_INCOMPLETE", "115 分页响应缺少完整的目录数据", retryable=True) from None

    @staticmethod
    def _parse_page(response, binding_id, parent_id, offset, previous_count, previous_version, page_size) -> DirectoryPage:
        path = response.get("path")
        if isinstance(path, list) and path and isinstance(path[-1], Mapping):
            actual_parent = _identifier(path[-1]["cid"])
            version = _field(path[-1], "te", "user_utime")
        else:
            actual_parent = _identifier(response["cid"])
            version = None
        if actual_parent != parent_id or "cid" in response and _identifier(response["cid"]) != parent_id:
            raise ValueError("unmatched directory")
        version = str(version) if version is not None else None
        count = _nonnegative(response["count"])
        rows = response["data"]
        if not isinstance(rows, list):
            raise ValueError("missing rows")
        entries = tuple(_cloud_entry(binding_id, row) for row in rows)
        end = offset + len(entries)
        if (
            _nonnegative(response["offset"]) != offset
            or previous_count is not None
            and (previous_count != count or previous_version != version)
            or len(entries) > page_size
            or end > count
            or end < count
            and not entries
            or any(entry.parent_id != parent_id for entry in entries)
        ):
            return DirectoryPage(entries, None, False)
        return DirectoryPage(entries, _encode_cursor(binding_id, parent_id, end, count, version) if end < count else None, end == count)

    async def stat(self, binding_id: str, file_id: str) -> CloudEntry:
        async with self._lock:
            _, client = await self._bound(binding_id)
            return await self._stat(client, binding_id, file_id)

    async def _stat(self, client: Any, binding_id: str, file_id: str) -> CloudEntry:
        _input_id(file_id)
        if file_id == "0":
            return CloudEntry(binding_id, "0", "0", "", True, 0, None, None, None)
        result = await self._request(client, "fs_file", file_id)
        rows = result.get("data")
        try:
            if isinstance(rows, list) and len(rows) == 1:
                rows = rows[0]
            entry = _cloud_entry(binding_id, rows)
            if entry.file_id != file_id:
                raise ValueError
            return entry
        except (KeyError, TypeError, ValueError):
            raise MediaWorkflowError("UPSTREAM_ERROR", "115 文件元数据与请求不一致", retryable=True) from None

    async def life_list(self, binding_id: str, payload: dict) -> dict:
        async with self._lock:
            _, client = await self._bound(binding_id)
            return await self._request(client, "life_list", payload)

    async def life_behavior_detail(self, binding_id: str, payload: dict) -> dict:
        async with self._lock:
            _, client = await self._bound(binding_id)
            return await self._request(client, "life_behavior_detail", payload)

    async def free_space_bytes(self, binding_id: str) -> int:
        async with self._lock:
            _, client = await self._bound(binding_id)
            result = await self._request(client, "fs_index_info")
        capacity = _field(result, "space_info", "data", default=result)
        try:
            if isinstance(capacity, Mapping):
                capacity = capacity.get("space_info", capacity)
            return _nonnegative(capacity["all_remain"]["size"])
        except (KeyError, TypeError, ValueError):
            raise MediaWorkflowError("TARGET_SPACE_UNKNOWN", "115 未返回可确认的可用字节数") from None

    async def _mutation(self, binding_id: str, method: str, *args, **kwargs) -> tuple[Mapping, Any]:
        _, client = await self._bound(binding_id, force=True)
        return await self._request(client, method, *args, write=True, **kwargs), client

    async def mkdir(self, binding_id: str, parent_id: str, name: str, operation_key: str) -> CloudEntry:
        _input_id(parent_id)
        _write_name(name)
        async with self._lock:
            await self._require_directory(binding_id, parent_id)
            result, client = await self._mutation(binding_id, "fs_mkdir", name, pid=parent_id)
            try:
                file_id = _identifier(result.get("cid"))
            except ValueError:
                raise _provider_error("", write=True) from None
            if file_id == "0":
                raise _provider_error("", write=True)
            return await self._after_write(client, binding_id, file_id, parent_id=parent_id, name=name, is_dir=True)

    async def rename(self, binding_id: str, file_id: str, name: str, operation_key: str) -> CloudEntry:
        _input_id(file_id, root=False)
        _write_name(name)
        async with self._lock:
            # The locked SDK's web fs_rename prints its payload. Its app endpoint uses the same wire fields.
            _, client = await self._mutation(binding_id, "fs_rename_app", (file_id, name))
            return await self._after_write(client, binding_id, file_id, name=name)

    async def move(self, binding_id: str, file_id: str, parent_id: str, operation_key: str) -> CloudEntry:
        _input_id(file_id, root=False)
        _input_id(parent_id)
        if file_id == parent_id:
            raise MediaWorkflowError("VALIDATION_ERROR", "无法将目录移入自身")
        async with self._lock:
            await self._require_directory(binding_id, parent_id)
            _, client = await self._mutation(binding_id, "fs_move", file_id, pid=parent_id)
            return await self._after_write(client, binding_id, file_id, parent_id=parent_id)

    async def copy(self, binding_id: str, file_id: str, parent_id: str, operation_key: str) -> None:
        _input_id(file_id, root=False)
        _input_id(parent_id)
        if file_id == parent_id:
            raise MediaWorkflowError("VALIDATION_ERROR", "无法将目录复制到自身")
        async with self._lock:
            await self._require_directory(binding_id, parent_id)
            await self._mutation(binding_id, "fs_copy", file_id, pid=parent_id)

    async def delete(self, binding_id: str, file_id: str, operation_key: str) -> None:
        _input_id(file_id, root=False)
        async with self._lock:
            _, client = await self._bound(binding_id, force=True)
            entry = await self._stat(client, binding_id, file_id)
            if entry.is_dir:
                page = await self._page(client, binding_id, file_id, None, 1)
                if page.entries or not page.complete or page.next_cursor is not None:
                    raise MediaWorkflowError("VALIDATION_ERROR", "请先逐项删除已经确认的目录内容")
            await self._request(client, "fs_delete", {"fid": file_id, "pid": entry.parent_id}, write=True)

    async def _require_directory(self, binding_id: str, parent_id: str) -> None:
        _, client = await self._bound(binding_id)
        if not (await self._stat(client, binding_id, parent_id)).is_dir:
            raise MediaWorkflowError("VALIDATION_ERROR", "115 目标必须是现有目录")

    async def _after_write(self, client: Any, binding_id: str, file_id: str, **expected) -> CloudEntry:
        try:
            entry = await self._stat(client, binding_id, file_id)
        except MediaWorkflowError:
            raise _provider_error("", write=True) from None
        if any(getattr(entry, key) != value for key, value in expected.items()):
            raise _provider_error("", write=True)
        return entry

    async def offline_submit(self, binding_id: str, magnet: str, parent_id: str) -> None:
        _input_id(parent_id, root=False)
        async with self._lock:
            await self._require_directory(binding_id, parent_id)
            await self._mutation(binding_id, "clouddownload_task_add_url", {"url": magnet, "wp_path_id": parent_id})

    async def offline_page(self, binding_id: str, page: int) -> Mapping:
        if type(page) is not int or page < 1:
            raise MediaWorkflowError("VALIDATION_ERROR", "115 离线任务页号无效")
        async with self._lock:
            _, client = await self._bound(binding_id)
            return await self._request(client, "clouddownload_task_list", page)

    async def receive_share_file(self, binding_id: str, share_code: str, receive_code: str | None, source_file_id: str, parent_id: str) -> None:
        _input_id(source_file_id, root=False)
        _input_id(parent_id, root=False)
        payload = {"share_code": share_code, "receive_code": receive_code or "", "file_id": source_file_id, "cid": parent_id}
        async with self._lock:
            await self._require_directory(binding_id, parent_id)
            _, client = await self._bound(binding_id, force=True)
            response = await self._invoke(client, "share_receive", payload, write=True)
            _check_share_receive_response(response)

    async def remove_empty_dir(self, binding_id: str, file_id: str, operation_key: str) -> None:
        _input_id(file_id, root=False)
        async with self._lock:
            owned_parent = await self._store.staging_parent(binding_id, file_id, operation_key)
            _, client = await self._bound(binding_id, force=True)
            entry = await self._stat(client, binding_id, file_id)
            if not entry.is_dir or entry.parent_id != owned_parent:
                raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "115 暂存目录身份已变化")
            page = await self._page(client, binding_id, file_id, None, 1)
            if not page.complete or page.entries or page.next_cursor is not None:
                raise MediaWorkflowError("STAGING_DIRECTORY_NOT_EMPTY", "115 暂存目录未确认清空")
            await self._request(client, "fs_delete", {"fid": file_id, "pid": owned_parent}, write=True)

    async def resolve_share_playback(self, binding_id: str, credential: dict, file_id: str, user_agent: str) -> PlaybackTarget:
        _input_id(file_id, root=False)
        async with self._lock:
            _, client = await self._bound(binding_id)
            payload = {"file_id": file_id, "share_code": credential["share_code"], "receive_code": credential.get("receive_code") or ""}
            url = await self._invoke(client, "share_download_url", payload, headers={"User-Agent": user_agent})
            return _playback_target(url, file_id, user_agent)

    async def resolve_playback(self, binding_id: str, file_id: str, user_agent: str) -> PlaybackTarget:
        async with self._lock:
            binding, client = await self._bound(binding_id)
            entry = await self._stat(client, binding_id, file_id)
            if entry.is_dir or not entry.pickcode:
                raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "115 文件缺少可用于播放的提取码")
            key = (binding_id, binding.credential_revision, file_id, entry.pickcode, entry.sha1, entry.size, entry.modified_at_ms, user_agent)
            now = self._store.jobs.clock()
            cached = self._playback_urls.pop(key, None)
            if cached is not None and cached[0] > now:
                self._playback_urls[key] = cached
                return replace(cached[1], headers=dict(cached[1].headers))
            try:
                url = await self._invoke(client, "download_url", entry.pickcode, user_agent=user_agent)
            except MediaWorkflowError as exc:
                await self._note_provider_failure(client, exc)
                raise
            target = _playback_target(url, file_id, user_agent)
            # Reuse a short-lived URL for this player's seeks and concurrent requests.
            expires = min(now + 300_000, target.expires_at_ms - 15_000) if target.expires_at_ms is not None else now + 300_000
            if expires > now:
                self._playback_urls[key] = (expires, target)
                if len(self._playback_urls) > 256:
                    self._playback_urls.popitem(last=False)
            return replace(target, headers=dict(target.headers))


def _playback_target(url: Any, file_id: str, user_agent: str) -> PlaybackTarget:
    try:
        parts = urlsplit(str(url))
        flags = parse_qs(parts.query, keep_blank_values=True)
        mode = flags.get("f", [""])[0]
        if not isinstance(url, str) or parts.scheme != "https" or not parts.hostname or parts.username is not None:
            raise ValueError
        if _identifier(getattr(url, "id", file_id)) != file_id or mode not in {"", "0", "1", "3"}:
            raise ValueError
        headers = {name.lower(): value for name, value in getattr(url, "headers", {}).items()}
        sdk_ua = headers.get("user-agent")
        cookie = headers.get("cookie")
        if (sdk_ua is not None and sdk_ua != user_agent) or (mode == "3" and not cookie):
            raise ValueError
        expires_at = _nonnegative(flags["t"][0]) * 1000 if "t" in flags else None
    except (AttributeError, TypeError, ValueError):
        raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "115 未返回可确认的播放目标") from None
    upstream_headers = {"User-Agent": user_agent}
    if cookie:
        upstream_headers["Cookie"] = cookie
    return PlaybackTarget(str(url), upstream_headers, expires_at, bool(cookie), mode in {"1", "3"})
